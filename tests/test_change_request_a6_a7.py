"""Change Request A6 & A7 regression tests: late-row recovery and 3-consecutive-slot incidents."""

import csv
from datetime import datetime, timezone
from pathlib import Path

import pytest

from src.config import Settings
from src.deduplicator import SlotBuffer
from src.incidents import (
    MIN_CONSECUTIVE_DOWN_SLOTS,
    detect_cell_down_runs,
)
from src.late_recovery import recover_late_kpi_file, validate_kpi_csv_schema
from src.models import CleanReading, parse_utc_timestamp
from src.pipeline import run_stage1_pipeline
from src.stage2_processor import run_stage2_analytics
from src.stage3_processor import run_stage3_incidents
from src.stage4_processor import run_stage4_sleeping_cells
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


# ---------- A7 Tests (3-consecutive-slot incident rule) ----------


def test_a7_07_two_consecutive_down_intervals_no_longer_create_incident():
    assert MIN_CONSECUTIVE_DOWN_SLOTS == 3
    readings = [
        _reading("MH0001-1", "MH0001", 10, 0, 0),
        _reading("MH0001-1", "MH0001", 10, 5, 0),
        _reading("MH0001-1", "MH0001", 10, 10, 300),
    ]
    assert detect_cell_down_runs(readings) == []


def test_a7_08_three_consecutive_down_intervals_create_incident():
    readings = [
        _reading("MH0001-1", "MH0001", 10, 0, 0),
        _reading("MH0001-1", "MH0001", 10, 5, 0),
        _reading("MH0001-1", "MH0001", 10, 10, 0),
        _reading("MH0001-1", "MH0001", 10, 15, 300),
    ]
    incs = detect_cell_down_runs(readings)
    assert len(incs) == 1
    assert (incs[0].start_ts, incs[0].end_ts) == (_ts(10, 0), _ts(10, 15))
    assert incs[0].duration_minutes == 15
    assert incs[0].slot_count == 3


def test_a7_09_four_or_more_consecutive_down_intervals_create_incident():
    readings = [
        _reading("MH0001-1", "MH0001", 10, 0, 0),
        _reading("MH0001-1", "MH0001", 10, 5, 0),
        _reading("MH0001-1", "MH0001", 10, 10, 0),
        _reading("MH0001-1", "MH0001", 10, 15, 0),
        _reading("MH0001-1", "MH0001", 10, 20, 300),
    ]
    incs = detect_cell_down_runs(readings)
    assert len(incs) == 1
    assert incs[0].duration_minutes == 20
    assert incs[0].slot_count == 4


def test_a7_10_missing_interval_breaks_run():
    # 2 down + missing + 2 down -> 0 incidents under 3-slot rule
    readings_2_gap_2 = [
        _reading("MH0001-1", "MH0001", 10, 0, 0),
        _reading("MH0001-1", "MH0001", 10, 5, 0),
        _reading("MH0001-1", "MH0001", 10, 15, 0),
        _reading("MH0001-1", "MH0001", 10, 20, 0),
    ]
    assert detect_cell_down_runs(readings_2_gap_2) == []

    # 3 down + missing + 3 down -> 2 separate incidents
    readings_3_gap_3 = [
        _reading("MH0001-1", "MH0001", 10, 0, 0),
        _reading("MH0001-1", "MH0001", 10, 5, 0),
        _reading("MH0001-1", "MH0001", 10, 10, 0),
        # 10:15 missing
        _reading("MH0001-1", "MH0001", 10, 20, 0),
        _reading("MH0001-1", "MH0001", 10, 25, 0),
        _reading("MH0001-1", "MH0001", 10, 30, 0),
    ]
    incs = detect_cell_down_runs(readings_3_gap_3)
    assert len(incs) == 2
    assert (incs[0].start_ts, incs[0].end_ts) == (_ts(10, 0), _ts(10, 15))
    assert (incs[1].start_ts, incs[1].end_ts) == (_ts(10, 20), _ts(10, 35))


def test_a7_12_decommissioned_cells_excluded_under_3_slot_rule():
    decomm_map = {"MH0001-1": _ts(10, 10)}
    # 2 down before 10:10 + 2 down at/after 10:10 -> only 2 pre-decomm slots -> NO incident!
    readings = [
        _reading("MH0001-1", "MH0001", 10, 0, 0),
        _reading("MH0001-1", "MH0001", 10, 5, 0),
        _reading("MH0001-1", "MH0001", 10, 10, 0),
        _reading("MH0001-1", "MH0001", 10, 15, 0),
    ]
    assert detect_cell_down_runs(readings, decommissioned_at_by_cell=decomm_map) == []


# ---------- A6 + A7 End-to-End Tests (Late-Row Recovery + Downstream Recomputation) ----------


def test_a6_schema_validation_rejects_mismatched_columns(tmp_path: Path):
    ref_csv = tmp_path / "kpi_5min.csv"
    ref_csv.write_text(
        "ingest_seq,ts,cell_id,dl_bytes_total,prb_util,rrc_conn,drop_calls,call_attempts,avail_sec\n",
        encoding="utf-8",
    )
    bad_late = tmp_path / "bad_late.csv"
    bad_late.write_text("ingest_seq,ts,cell_id,wrong_col\n1,2026-12-07T00:00:00Z,MH0001-1,100\n", encoding="utf-8")
    with pytest.raises(ValueError, match="schema mismatch"):
        validate_kpi_csv_schema(bad_late, ref_csv)


def test_a6_ordinary_r2_watermark_preserved_outside_late_recovery():
    """Ordinary ingestion still enforces the 2-hour watermark (SlotBuffer unchanged)."""
    buf = SlotBuffer(watermark_seconds=7200)
    buf.add(
        CleanReading(
            ingest_seq=1,
            ts=parse_utc_timestamp("2026-12-07T00:00:00Z"),
            cell_id="MH0001-1",
            site_id="MH0001",
            cluster="CL-01",
            vendor="ALPHA",
            band_mhz=700,
            dl_bytes_total=100,
            prb_util_raw=10.0,
            rrc_conn=1,
            drop_calls=0,
            call_attempts=1,
            avail_sec=300,
        )
    )
    buf.add(
        CleanReading(
            ingest_seq=2,
            ts=parse_utc_timestamp("2026-12-07T05:00:00Z"),
            cell_id="MH0001-1",
            site_id="MH0001",
            cluster="CL-01",
            vendor="ALPHA",
            band_mhz=700,
            dl_bytes_total=200,
            prb_util_raw=10.0,
            rrc_conn=1,
            drop_calls=0,
            call_attempts=1,
            avail_sec=300,
        )
    )
    ready = buf.pop_finalized()
    assert len(ready) == 1
    assert ready[0].ts == parse_utc_timestamp("2026-12-07T00:00:00Z")


def test_a6_and_a7_end_to_end_late_recovery_scenarios(tmp_path: Path):
    """Covers tests 1-6 and 11:
    1. Late row filling a missing slot (exceeding 2h watermark by >18 hours).
    2. Late row replacing existing reading via higher ingest_seq.
    3. Incoming late row losing to stored reading with higher ingest_seq.
    4. Late row changing the following reading's traffic delta.
    5. Reprocessing the same late file twice idempotently.
    6. Site-level merging and IST->UTC maintenance under the 3-slot threshold.
    """
    cells_csv = tmp_path / "cells.csv"
    with open(cells_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["cell_id", "site_id", "cluster", "vendor", "band_mhz", "status", "decommissioned_at"])
        w.writerow(["MH0001-1", "MH0001", "CL-01", "ALPHA", 700, "active", ""])
        w.writerow(["MH0001-2", "MH0001", "CL-01", "ALPHA", 1800, "active", ""])
        w.writerow(["MH0002-1", "MH0002", "CL-01", "CHARLIE", 700, "active", ""])

    maint_csv = tmp_path / "maintenance.csv"
    # 2026-12-07 06:30-07:30 IST = 2026-12-07 01:00-02:00 UTC for MH0001
    maint_csv.write_text(
        "ticket,site_id,activity,start_ist,end_ist\n"
        "CHG-1,MH0001,Upgrade,2026-12-07 06:30,2026-12-07 07:30\n",
        encoding="utf-8",
    )

    kpi_csv = tmp_path / "kpi_5min.csv"
    # Baseline readings up to 23:00Z (>20h after 01:00Z slots, well beyond 2h watermark!):
    # - MH0001-1 has down slots at 01:00, 01:05 (01:10 is MISSING -> no incident initially!)
    # - MH0001-2 has down slots at 01:05, 01:10, 01:15 -> planned incident [01:05, 01:20)
    # - MH0002-1 has 00:00 (counter=100, seq=50) and 00:10 (counter=500, seq=200) -> 00:05 is MISSING so initial 00:10 delta = 400!
    # - MH0002-1 also has 00:15 (counter=600, seq=300) which must BEAT a late row with seq=150!
    # - MH0002-1 has 00:20 (counter=700, seq=100) which must BE REPLACED by a late row with seq=999 (counter=800)!
    # - MH0002-1 at 23:00 advances watermark >22h past 00:00.
    base_rows = [
        [10, "2026-12-07T00:00:00Z", "MH0002-1", 100, "0.20", 1, 0, 1, 300],
        [50, "2026-12-07T00:10:00Z", "MH0002-1", 500, "0.20", 1, 0, 1, 300],
        [300, "2026-12-07T00:15:00Z", "MH0002-1", 600, "0.20", 1, 0, 1, 300],
        [100, "2026-12-07T00:20:00Z", "MH0002-1", 700, "0.20", 1, 0, 1, 300],
        [110, "2026-12-07T01:00:00Z", "MH0001-1", 1000, "0.0", 0, 0, 0, 0],
        [120, "2026-12-07T01:05:00Z", "MH0001-1", 1000, "0.0", 0, 0, 0, 0],
        [130, "2026-12-07T01:05:00Z", "MH0001-2", 1000, "0.0", 0, 0, 0, 0],
        [140, "2026-12-07T01:10:00Z", "MH0001-2", 1000, "0.0", 0, 0, 0, 0],
        [150, "2026-12-07T01:15:00Z", "MH0001-2", 1000, "0.0", 0, 0, 0, 0],
        [400, "2026-12-07T23:00:00Z", "MH0002-1", 900, "0.20", 1, 0, 1, 300],
    ]
    with open(kpi_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["ingest_seq", "ts", "cell_id", "dl_bytes_total", "prb_util", "rrc_conn", "drop_calls", "call_attempts", "avail_sec"])
        w.writerows(sorted(base_rows, key=lambda r: r[0]))

    late_csv = tmp_path / "kpi_late.csv"
    # Late file arrives >20 hours after the 00:05 / 01:10 slots:
    # 1. Inserts MH0002-1 @ 00:05 (counter=350, seq=901) -> changes 00:10 delta from 400 to 500-350=150!
    # 2. Attempts MH0002-1 @ 00:15 (counter=999, seq=150) -> LOSES to stored seq=300 (ignored)!
    # 3. Replaces MH0002-1 @ 00:20 (counter=800, seq=999) -> BEATS stored seq=100 (replaced -> delta=200, 23:00 delta becomes 100)!
    # 4. Inserts MH0001-1 @ 01:10 (avail=0, seq=995) -> completes 3-slot outage [01:00, 01:15) which merges with MH0001-2 [01:05, 01:20) into ONE planned site incident [01:00, 01:20)!
    late_rows = [
        [901, "2026-12-07T00:05:00Z", "MH0002-1", 350, "0.30", 1, 0, 1, 300],
        [150, "2026-12-07T00:15:00Z", "MH0002-1", 999, "0.90", 9, 0, 9, 300],
        [999, "2026-12-07T00:20:00Z", "MH0002-1", 800, "0.40", 1, 0, 1, 300],
        [995, "2026-12-07T01:10:00Z", "MH0001-1", 1000, "0.0", 0, 0, 0, 0],
    ]
    with open(late_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["ingest_seq", "ts", "cell_id", "dl_bytes_total", "prb_util", "rrc_conn", "drop_calls", "call_attempts", "avail_sec"])
        w.writerows(late_rows)

    test_db = "digiplus_kpi_test_a6_a7"
    settings = Settings(
        mongo_db_name=test_db,
        workers=2,
        batch_size=3,
        queue_maxsize=4,
        kpi_csv_path=str(kpi_csv),
        late_kpi_csv_path=str(late_csv),
        cells_csv_path=str(cells_csv),
        maintenance_csv_path=str(maint_csv),
    )

    client = get_mongo_client(settings.mongo_uri)
    try:
        run_stage1_pipeline(settings, drop_readings=True)
        run_stage2_analytics(settings)
        s3_before = run_stage3_incidents(settings)
        run_stage4_sleeping_cells(settings, print_report=False)

        db = client[test_db]
        # Before late recovery: MH0002-1 @ 00:10 delta was 400; MH0001 had only MH0001-2 [01:05, 01:20)
        assert db["readings"].find_one({"cell_id": "MH0002-1", "ts": _ts(0, 10)})["traffic_bytes"] == 400
        assert s3_before.planned_incidents_count == 1
        assert db["incidents"].find_one()["contributing_cell_ids"] == ["MH0001-2"]

        # Run recovery 1
        res1 = recover_late_kpi_file(settings)
        assert res1.late_rows_read == 4
        assert res1.inserted_count == 2
        assert res1.replaced_count == 1
        assert res1.ignored_count == 1
        assert res1.clean_readings_count == 12

        # Verify following delta changed: 00:05(350) -> 00:10(500) => 150!
        assert db["readings"].find_one({"cell_id": "MH0002-1", "ts": _ts(0, 10)})["traffic_bytes"] == 150
        # Verify stored higher seq won at 00:15 (seq=300 retained, counter=600)
        doc_015 = db["readings"].find_one({"cell_id": "MH0002-1", "ts": _ts(0, 15)})
        assert doc_015["ingest_seq"] == 300
        assert doc_015["dl_bytes_total"] == 600
        # Verify incoming higher seq replaced 00:20 (seq=999, counter=800 -> delta=200, and 23:00 delta became 100)
        assert db["readings"].find_one({"cell_id": "MH0002-1", "ts": _ts(0, 20)})["traffic_bytes"] == 200
        assert db["readings"].find_one({"cell_id": "MH0002-1", "ts": _ts(23, 0)})["traffic_bytes"] == 100

        # Verify site-level merge & planned classification under 3-slot threshold: [01:00, 01:20) with both cells!
        assert res1.planned_incidents_count == 1
        assert res1.unplanned_incidents_count == 0
        inc_doc = db["incidents"].find_one()
        assert inc_doc["contributing_cell_ids"] == ["MH0001-1", "MH0001-2"]
        assert inc_doc["duration_minutes"] == 20
        assert inc_doc["maintenance_ticket"] == "CHG-1"

        # Run recovery 2 -> completely idempotent (0 inserted, 0 replaced, 4 ignored, identical totals!)
        res2 = recover_late_kpi_file(settings)
        assert res2.inserted_count == 0
        assert res2.replaced_count == 0
        assert res2.ignored_count == 4
        assert res2.clean_readings_count == 12
        assert res2.total_traffic_gb == res1.total_traffic_gb
        assert res2.mean_prb == res1.mean_prb
        assert res2.planned_incidents_count == 1
        assert res2.unplanned_incidents_count == 0
        assert db["readings"].count_documents({}) == 12
        assert db["incidents"].count_documents({}) == 1
    finally:
        client.drop_database(test_db)
        client.close()


def test_a6_near_miss_summary_refreshed_preserving_unaffected_sites(tmp_path: Path):
    """Late recovery promoting an affected near miss to confirmed updates global near_miss_windows_count accurately."""
    cells_csv = tmp_path / "cells.csv"
    with open(cells_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["cell_id", "site_id", "cluster", "vendor", "band_mhz", "status", "decommissioned_at"])
        w.writerow(["MH0001-1", "MH0001", "CL-01", "ALPHA", 700, "active", ""])
        w.writerow(["MH0001-2", "MH0001", "CL-01", "ALPHA", 1800, "active", ""])
        w.writerow(["MH0002-1", "MH0002", "CL-02", "ALPHA", 700, "active", ""])
        w.writerow(["MH0002-2", "MH0002", "CL-02", "ALPHA", 1800, "active", ""])

    maint_csv = tmp_path / "maintenance.csv"
    maint_csv.write_text("ticket,site_id,activity,start_ist,end_ist\n", encoding="utf-8")

    # Helper to append a 5-min series with seed slot at start - 5m
    rows = []
    seq = 1

    def add_slots(cell_id: str, day: int, start_min: int, deltas: list[int], skip_indices: set[int] | None = None):
        nonlocal seq
        counter = 1_000_000_000
        # Seed slot at 09:55
        rows.append([seq, f"2026-12-0{day}T09:55:00Z", cell_id, counter, "20.0", 10, 0, 20, 300])
        seq += 1
        for idx, d in enumerate(deltas):
            counter += d
            if skip_indices and idx in skip_indices:
                continue
            mm = start_min + 5 * idx
            hh = 10 + mm // 60
            mm = mm % 60
            rows.append([seq, f"2026-12-0{day}T{hh:02d}:{mm:02d}:00Z", cell_id, counter, "20.0", 10, 0, 20, 300])
            seq += 1

    # MH0001 (unaffected by late CSV): 5-slot near miss (10:00..10:20)
    add_slots("MH0001-1", 7, 0, [200_000_000] * 5)
    add_slots("MH0001-1", 8, 0, [0] * 5)
    add_slots("MH0001-2", 8, 0, [150_000_000] * 5)

    # MH0002 (affected by late CSV): Day 1 has 6 busy slots; Day 2 has slots 0..4 (5-slot near miss) + slot 5 missing!
    add_slots("MH0002-1", 7, 0, [200_000_000] * 6)
    add_slots("MH0002-1", 8, 0, [0] * 6, skip_indices={5})
    add_slots("MH0002-2", 8, 0, [150_000_000] * 6)

    kpi_csv = tmp_path / "kpi_5min.csv"
    with open(kpi_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["ingest_seq", "ts", "cell_id", "dl_bytes_total", "prb_util", "rrc_conn", "drop_calls", "call_attempts", "avail_sec"])
        w.writerows(sorted(rows, key=lambda r: r[0]))

    # Late CSV restores slot 5 (10:25) for MH0002-1 with 0 traffic delta -> MH0002-1 becomes confirmed (0 near misses on MH0002)!
    late_csv = tmp_path / "kpi_late.csv"
    with open(late_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["ingest_seq", "ts", "cell_id", "dl_bytes_total", "prb_util", "rrc_conn", "drop_calls", "call_attempts", "avail_sec"])
        w.writerow([seq + 100, "2026-12-08T10:25:00Z", "MH0002-1", 1_000_000_000, "20.0", 0, 0, 0, 300])

    test_db = "digiplus_kpi_test_a6_nearmiss"
    settings = Settings(
        mongo_db_name=test_db,
        workers=2,
        batch_size=5,
        queue_maxsize=4,
        kpi_csv_path=str(kpi_csv),
        late_kpi_csv_path=str(late_csv),
        cells_csv_path=str(cells_csv),
        maintenance_csv_path=str(maint_csv),
    )

    client = get_mongo_client(settings.mongo_uri)
    try:
        run_stage1_pipeline(settings, drop_readings=True)
        run_stage2_analytics(settings)
        run_stage3_incidents(settings)
        s4_before = run_stage4_sleeping_cells(settings, print_report=False)

        db = client[test_db]
        # Before recovery: both MH0001-1 (5 slots) and MH0002-1 (5 slots) are near misses -> 2 near misses, 0 confirmed
        assert len(s4_before.confirmed_cell_ids) == 0
        assert len(s4_before.near_miss_windows) == 2
        assert db["analytics_summary"].find_one({"_id": "kpi_summary"})["near_miss_windows_count"] == 2

        res = recover_late_kpi_file(settings)
        summary = db["analytics_summary"].find_one({"_id": "kpi_summary"})
        # After recovery: MH0002-1 promoted to confirmed; MH0001-1 unaffected near miss remains -> near_miss_windows_count = 1!
        assert res.sleeping_cell_ids == ["MH0002-1"]
        assert summary["sleeping_cells_count"] == 1
        assert summary["near_miss_windows_count"] == 1
    finally:
        client.drop_database(test_db)
        client.close()
