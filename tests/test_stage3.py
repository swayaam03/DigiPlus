"""Stage 3 unit and integration tests covering down slots, incident merging, maintenance, decommissioning, and idempotency."""

import csv
from datetime import datetime, timezone
from pathlib import Path

from src.config import Settings
from src.incidents import (
    CellIncident,
    MaintenanceWindow,
    classify_incident,
    convert_ist_to_utc,
    detect_cell_down_runs,
    is_down_slot,
    load_maintenance_windows,
    merge_site_incidents,
)
from src.pipeline import run_stage1_pipeline
from src.stage2_processor import run_stage2_analytics
from src.stage3_processor import run_stage3_incidents
from src.storage import get_mongo_client


def _ts(hh: int, mm: int, day: int = 7) -> datetime:
    return datetime(2026, 12, day, hh, mm, tzinfo=timezone.utc)


def _reading(cell_id: str, site_id: str, hh: int, mm: int, avail_sec: int, day: int = 7) -> dict:
    return {
        "cell_id": cell_id,
        "site_id": site_id,
        "ts": _ts(hh, mm, day),
        "avail_sec": avail_sec,
    }


def test_01_two_consecutive_down_slots():
    assert is_down_slot(0) is True
    assert is_down_slot(1) is False
    assert is_down_slot(None) is False

    readings = [
        _reading("MH0001-1", "MH0001", 10, 0, 0),
        _reading("MH0001-1", "MH0001", 10, 5, 0),
        _reading("MH0001-1", "MH0001", 10, 10, 300),
    ]
    incs = detect_cell_down_runs(readings, min_consecutive_slots=2)
    assert len(incs) == 1
    assert incs[0].start_ts == _ts(10, 0)
    assert incs[0].end_ts == _ts(10, 10)
    assert incs[0].duration_minutes == 10
    assert incs[0].slot_count == 2


def test_02_three_consecutive_down_slots():
    readings = [
        _reading("MH0001-1", "MH0001", 10, 0, 0),
        _reading("MH0001-1", "MH0001", 10, 5, 0),
        _reading("MH0001-1", "MH0001", 10, 10, 0),
        _reading("MH0001-1", "MH0001", 10, 15, 100),
    ]
    incs = detect_cell_down_runs(readings, min_consecutive_slots=2)
    assert len(incs) == 1
    assert incs[0].start_ts == _ts(10, 0)
    assert incs[0].end_ts == _ts(10, 15)
    assert incs[0].duration_minutes == 15
    assert incs[0].slot_count == 3


def test_03_single_down_slot_produces_no_incident():
    readings = [
        _reading("MH0001-1", "MH0001", 10, 0, 300),
        _reading("MH0001-1", "MH0001", 10, 5, 0),
        _reading("MH0001-1", "MH0001", 10, 10, 300),
    ]
    assert detect_cell_down_runs(readings) == []


def test_04_missing_reading_breaks_down_run():
    # 10:00 down, 10:05 MISSING, 10:10 down -> neither is >=2 consecutive slots
    readings = [
        _reading("MH0001-1", "MH0001", 10, 0, 0),
        _reading("MH0001-1", "MH0001", 10, 10, 0),
    ]
    assert detect_cell_down_runs(readings) == []


def test_05_normal_availability_between_down_slots_breaks_run():
    readings = [
        _reading("MH0001-1", "MH0001", 10, 0, 0),
        _reading("MH0001-1", "MH0001", 10, 5, 100),
        _reading("MH0001-1", "MH0001", 10, 10, 0),
    ]
    assert detect_cell_down_runs(readings) == []


def test_06_timestamp_gap_breaks_down_run_into_separate_runs():
    # Two down slots [10:00, 10:05], gap at 10:10, two down slots [10:15, 10:20] -> 2 separate incidents
    readings = [
        _reading("MH0001-1", "MH0001", 10, 0, 0),
        _reading("MH0001-1", "MH0001", 10, 5, 0),
        # 10:10 missing
        _reading("MH0001-1", "MH0001", 10, 15, 0),
        _reading("MH0001-1", "MH0001", 10, 20, 0),
    ]
    incs = detect_cell_down_runs(readings, min_consecutive_slots=2)
    assert len(incs) == 2
    assert (incs[0].start_ts, incs[0].end_ts) == (_ts(10, 0), _ts(10, 10))
    assert (incs[1].start_ts, incs[1].end_ts) == (_ts(10, 15), _ts(10, 25))


def test_07_overlapping_incidents_same_site_merge():
    cell_incs = [
        CellIncident("MH0001-1", "MH0001", _ts(10, 0), _ts(10, 20), 20, 4),
        CellIncident("MH0001-2", "MH0001", _ts(10, 10), _ts(10, 30), 20, 4),
    ]
    merged = merge_site_incidents(cell_incs)
    assert len(merged) == 1
    assert merged[0]["site_id"] == "MH0001"
    assert merged[0]["start_ts"] == _ts(10, 0)
    assert merged[0]["end_ts"] == _ts(10, 30)
    assert merged[0]["duration_minutes"] == 30
    assert merged[0]["contributing_cell_ids"] == ["MH0001-1", "MH0001-2"]


def test_08_incidents_from_different_sites_never_merge():
    cell_incs = [
        CellIncident("MH0001-1", "MH0001", _ts(10, 0), _ts(10, 20), 20, 4),
        CellIncident("MH0002-1", "MH0002", _ts(10, 5), _ts(10, 25), 20, 4),
    ]
    merged = merge_site_incidents(cell_incs)
    assert len(merged) == 2
    assert [m["site_id"] for m in merged] == ["MH0001", "MH0002"]


def test_09_touching_intervals_remain_separate():
    # [10:00, 10:10) and [10:10, 10:20) only touch -> must NOT merge
    cell_incs = [
        CellIncident("MH0001-1", "MH0001", _ts(10, 0), _ts(10, 10), 10, 2),
        CellIncident("MH0001-2", "MH0001", _ts(10, 10), _ts(10, 20), 10, 2),
    ]
    merged = merge_site_incidents(cell_incs)
    assert len(merged) == 2
    assert (merged[0]["start_ts"], merged[0]["end_ts"]) == (_ts(10, 0), _ts(10, 10))
    assert (merged[1]["start_ts"], merged[1]["end_ts"]) == (_ts(10, 10), _ts(10, 20))


def test_10_incident_fully_inside_maintenance_is_planned():
    windows = {
        "MH0001": [
            MaintenanceWindow("CHG-1", "MH0001", "Upgrade", _ts(1, 0), _ts(3, 0))
        ]
    }
    cls, ticket = classify_incident("MH0001", _ts(1, 30), _ts(2, 15), windows)
    assert cls == "planned"
    assert ticket == "CHG-1"

    # Different site must stay unplanned
    cls_other, ticket_other = classify_incident("MH0002", _ts(1, 30), _ts(2, 15), windows)
    assert cls_other == "unplanned"
    assert ticket_other is None


def test_11_incident_partially_outside_maintenance_is_unplanned():
    windows = {
        "MH0001": [
            MaintenanceWindow("CHG-1", "MH0001", "Upgrade", _ts(1, 0), _ts(3, 0))
        ]
    }
    cls_early, _ = classify_incident("MH0001", _ts(0, 55), _ts(2, 0), windows)
    cls_late, _ = classify_incident("MH0001", _ts(2, 0), _ts(3, 5), windows)
    assert cls_early == "unplanned"
    assert cls_late == "unplanned"


def test_12_incident_exact_maintenance_boundaries_is_planned():
    windows = {
        "MH0001": [
            MaintenanceWindow("CHG-1", "MH0001", "Upgrade", _ts(1, 0), _ts(3, 0))
        ]
    }
    cls, ticket = classify_incident("MH0001", _ts(1, 0), _ts(3, 0), windows)
    assert cls == "planned"
    assert ticket == "CHG-1"


def test_13_maintenance_timezone_conversion_ist_to_utc(tmp_path: Path):
    # 2026-12-08 01:30 IST -> 2026-12-07 20:00 UTC
    assert convert_ist_to_utc("2026-12-08 01:30") == _ts(20, 0, day=7)
    assert convert_ist_to_utc("2026-12-08 05:30") == _ts(0, 0, day=8)

    maint_csv = tmp_path / "maintenance.csv"
    maint_csv.write_text(
        "ticket,site_id,activity,start_ist,end_ist\n"
        "CHG-100,MH8760,Upgrade,2026-12-08 01:30,2026-12-08 04:00\n",
        encoding="utf-8",
    )
    loaded = load_maintenance_windows(maint_csv)
    w = loaded["MH8760"][0]
    assert w.start_utc == _ts(20, 0, day=7)
    assert w.end_utc == _ts(22, 30, day=7)


def test_14_decommissioned_cell_excludes_post_decommission_incidents():
    decomm_at = _ts(10, 10)
    decomm_map = {"MH0001-1": decomm_at}
    # 09:55, 10:00 are before 10:10 -> valid pre-decomm incident [09:55, 10:05)
    # 10:10, 10:15 are >= decommissioned_at -> must NOT produce an incident!
    readings = [
        _reading("MH0001-1", "MH0001", 9, 55, 0),
        _reading("MH0001-1", "MH0001", 10, 0, 0),
        _reading("MH0001-1", "MH0001", 10, 5, 300),
        _reading("MH0001-1", "MH0001", 10, 10, 0),
        _reading("MH0001-1", "MH0001", 10, 15, 0),
        _reading("MH0001-1", "MH0001", 10, 20, 0),
    ]
    incs = detect_cell_down_runs(readings, decommissioned_at_by_cell=decomm_map, min_consecutive_slots=2)
    assert len(incs) == 1
    assert (incs[0].start_ts, incs[0].end_ts) == (_ts(9, 55), _ts(10, 5))

    # Even a run crossing the boundary (10:05 down, 10:10 down) must NOT cross decommissioned_at
    crossing_readings = [
        _reading("MH0001-1", "MH0001", 10, 5, 0),
        _reading("MH0001-1", "MH0001", 10, 10, 0),
        _reading("MH0001-1", "MH0001", 10, 15, 0),
    ]
    assert detect_cell_down_runs(crossing_readings, decommissioned_at_by_cell=decomm_map) == []


def test_15_and_16_end_to_end_multiple_overlapping_cells_idempotency_and_stale_cleanup(tmp_path: Path):
    """Verify full Stage 1->2->3 flow: multi-cell merging, evidence retention, summary preservation, idempotency, stale removal."""
    cells_csv = tmp_path / "cells.csv"
    with open(cells_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["cell_id", "site_id", "cluster", "vendor", "band_mhz", "status", "decommissioned_at"])
        w.writerow(["MH0001-1", "MH0001", "CL-01", "ALPHA", 700, "active", ""])
        w.writerow(["MH0001-2", "MH0001", "CL-01", "ALPHA", 1800, "active", ""])
        w.writerow(["MH0001-3", "MH0001", "CL-01", "ALPHA", 2300, "active", ""])
        w.writerow(["MH0002-1", "MH0002", "CL-01", "CHARLIE", 700, "decommissioned", "2026-12-07T02:00:00Z"])

    maint_csv = tmp_path / "maintenance.csv"
    # Window for MH0001: 2026-12-07 06:30 to 07:30 IST = 2026-12-07 01:00 to 02:00 UTC
    maint_csv.write_text(
        "ticket,site_id,activity,start_ist,end_ist\n"
        "CHG-1,MH0001,Upgrade,2026-12-07 06:30,2026-12-07 07:30\n",
        encoding="utf-8",
    )

    kpi_csv = tmp_path / "kpi.csv"
    # MH0001-1 down [01:00, 01:15) (3 slots)
    # MH0001-2 down [01:10, 01:25) (3 slots)
    # MH0001-3 down [01:20, 01:30) (2 slots)
    # All three overlap pairwise into ONE planned site incident [01:00, 01:30) (30 min, 3 cells)
    #
    # MH0001-1 also has an unplanned outage [03:00, 03:10) (2 slots)
    # MH0002-1 (decomm at 02:00) has down slots at 02:00 & 02:05 -> excluded!
    rows = [
        [1, "2026-12-07T01:00:00Z", "MH0001-1", 1_000_000_000, "10.0", 0, 0, 0, 0],
        [2, "2026-12-07T01:05:00Z", "MH0001-1", 1_000_000_000, "10.0", 0, 0, 0, 0],
        [3, "2026-12-07T01:10:00Z", "MH0001-1", 1_000_000_000, "10.0", 0, 0, 0, 0],
        [4, "2026-12-07T01:10:00Z", "MH0001-2", 1_000_000_000, "10.0", 0, 0, 0, 0],
        [5, "2026-12-07T01:15:00Z", "MH0001-2", 1_000_000_000, "10.0", 0, 0, 0, 0],
        [6, "2026-12-07T01:20:00Z", "MH0001-2", 1_000_000_000, "10.0", 0, 0, 0, 0],
        [7, "2026-12-07T01:20:00Z", "MH0001-3", 1_000_000_000, "10.0", 0, 0, 0, 0],
        [8, "2026-12-07T01:25:00Z", "MH0001-3", 1_000_000_000, "10.0", 0, 0, 0, 0],
        [9, "2026-12-07T03:00:00Z", "MH0001-1", 1_500_000_000, "20.0", 0, 0, 0, 0],
        [10, "2026-12-07T03:05:00Z", "MH0001-1", 1_500_000_000, "20.0", 0, 0, 0, 0],
        [11, "2026-12-07T02:00:00Z", "MH0002-1", 500_000_000, "0.5", 0, 0, 0, 0],
        [12, "2026-12-07T02:05:00Z", "MH0002-1", 500_000_000, "0.5", 0, 0, 0, 0],
    ]
    with open(kpi_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["ingest_seq", "ts", "cell_id", "dl_bytes_total", "prb_util", "rrc_conn", "drop_calls", "call_attempts", "avail_sec"])
        w.writerows(rows)

    test_db = "digiplus_kpi_test_stage3"
    settings = Settings(
        mongo_db_name=test_db,
        workers=2,
        batch_size=4,
        queue_maxsize=4,
        incident_min_consecutive_slots=2,
        kpi_csv_path=str(kpi_csv),
        cells_csv_path=str(cells_csv),
        maintenance_csv_path=str(maint_csv),
    )

    client = get_mongo_client(settings.mongo_uri)
    try:
        run_stage1_pipeline(settings, drop_readings=True)
        s2 = run_stage2_analytics(settings)

        # Insert a fake stale incident before running Stage 3 to test stale cleanup
        db = client[test_db]
        db["incidents"].insert_one(
            {
                "incident_id": "STALE_001",
                "site_id": "MH9999",
                "start_ts": _ts(0, 0),
                "end_ts": _ts(0, 10),
                "classification": "unplanned",
            }
        )

        res1 = run_stage3_incidents(settings)
        res2 = run_stage3_incidents(settings)

        assert res1.cell_incidents_count == 4
        assert res1.site_incidents_count == 2
        assert res1.planned_incidents_count == 1
        assert res1.unplanned_incidents_count == 1
        assert res1.decommissioned_cells_count == 1
        assert res1.stale_removed_count == 1

        # Second run is completely idempotent
        assert res2.cell_incidents_count == 4
        assert res2.site_incidents_count == 2
        assert res2.planned_incidents_count == 1
        assert res2.unplanned_incidents_count == 1
        assert res2.stale_removed_count == 0
        assert db["incidents"].count_documents({}) == 2

        planned_doc = db["incidents"].find_one({"classification": "planned"})
        assert planned_doc is not None
        assert planned_doc["maintenance_ticket"] == "CHG-1"
        assert planned_doc["duration_minutes"] == 30
        assert planned_doc["contributing_cell_ids"] == ["MH0001-1", "MH0001-2", "MH0001-3"]
        assert len(planned_doc["cell_incidents"]) == 3

        # Stage 2 analytics_summary fields must remain intact alongside Stage 3 fields
        summary = db["analytics_summary"].find_one({"_id": "kpi_summary"})
        assert summary["total_traffic_gb"] == s2.total_traffic_gb
        assert summary["mean_prb"] == s2.mean_prb
        assert summary["unplanned_incidents_count"] == 1
        assert summary["planned_incidents_count"] == 1
    finally:
        client.drop_database(test_db)
        client.close()
