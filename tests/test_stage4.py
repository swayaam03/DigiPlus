"""Stage 4 unit and integration tests for sleeping-cell detection, peer validation, and idempotency."""

import csv
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.config import Settings
from src.models import CellMetadata
from src.pipeline import run_stage1_pipeline
from src.sleeping_cells import (
    SleepingCellConfig,
    compute_valid_five_minute_traffic,
    detect_sleeping_cells,
    is_low_ratio_day2_slot,
)
from src.stage2_processor import run_stage2_analytics
from src.stage3_processor import run_stage3_incidents
from src.stage4_processor import run_stage4_sleeping_cells
from src.storage import get_mongo_client


def _dt(day: int, hh: int, mm: int) -> datetime:
    return datetime(2026, 12, day, hh, mm, tzinfo=timezone.utc)


def _build_cell_meta(
    cell_id: str,
    site_id: str = "MH0001",
    decommissioned_at: datetime | None = None,
) -> CellMetadata:
    return CellMetadata(
        cell_id=cell_id,
        site_id=site_id,
        cluster="CL-01",
        vendor="ALPHA",
        band_mhz=700,
        status="decommissioned" if decommissioned_at else "active",
        decommissioned_at=decommissioned_at,
    )


def _add_series(
    readings: list[dict],
    cell_id: str,
    site_id: str,
    start_ts: datetime,
    deltas: list[int | None],
    avail_list: list[int] | None = None,
    rrc_list: list[int] | None = None,
    calls_list: list[int] | None = None,
    initial_counter: int = 1_000_000_000,
) -> None:
    """Append synthetic readings; delta=None omits that timestamp to create a missing slot."""
    counter = initial_counter
    # Seed baseline slot 5 minutes before start_ts so start_ts itself has valid 5-min traffic.
    readings.append(
        {
            "cell_id": cell_id,
            "site_id": site_id,
            "ts": start_ts - timedelta(minutes=5),
            "dl_bytes_total": counter,
            "avail_sec": 300,
            "rrc_conn": 10,
            "call_attempts": 20,
        }
    )
    for idx, delta in enumerate(deltas):
        ts = start_ts + timedelta(minutes=5 * idx)
        if delta is None:
            continue
        counter += delta
        readings.append(
            {
                "cell_id": cell_id,
                "site_id": site_id,
                "ts": ts,
                "dl_bytes_total": counter,
                "avail_sec": avail_list[idx] if avail_list else 300,
                "rrc_conn": rrc_list[idx] if rrc_list else 5,
                "call_attempts": calls_list[idx] if calls_list else 10,
            }
        )


def _default_cfg() -> SleepingCellConfig:
    return SleepingCellConfig(
        slot_minutes=5,
        traffic_ratio_threshold=0.05,
        min_day1_busy_traffic_bytes=50_000_000,
        min_consecutive_slots=6,
        min_near_miss_slots=2,
        peer_min_avg_traffic_bytes=25_000_000,
        min_active_peers=1,
        min_active_peer_ratio=0.5,
    )


def _two_cell_site_meta(decomm_at: datetime | None = None) -> dict[str, CellMetadata]:
    return {
        "MH0001-1": _build_cell_meta("MH0001-1", "MH0001", decommissioned_at=decomm_at),
        "MH0001-2": _build_cell_meta("MH0001-2", "MH0001"),
    }


def _run_detect(readings: list[dict], meta: dict[str, CellMetadata], cfg: SleepingCellConfig | None = None):
    ordered = sorted(readings, key=lambda r: (r["cell_id"], r["ts"]))
    traffic = compute_valid_five_minute_traffic(ordered, slot_minutes=5)
    return detect_sleeping_cells(traffic, meta, cfg or _default_cfg(), day2_start=_dt(8, 0, 0))


def test_01_and_02_ratio_below_vs_exact_threshold():
    assert is_low_ratio_day2_slot(4_999_999, 100_000_000, 0.05) is True
    assert is_low_ratio_day2_slot(5_000_000, 100_000_000, 0.05) is False

    readings: list[dict] = []
    # Day 1 busy (100 MB/slot) for 6 slots
    _add_series(readings, "MH0001-1", "MH0001", _dt(7, 10, 0), [100_000_000] * 6)
    # Day 2 exactly 5% (5 MB/slot) -> must NOT qualify
    _add_series(readings, "MH0001-1", "MH0001", _dt(8, 10, 0), [5_000_000] * 6)
    _add_series(readings, "MH0001-2", "MH0001", _dt(8, 10, 0), [100_000_000] * 6)

    assert _run_detect(readings, _two_cell_site_meta()) == []


def test_03_and_04_quiet_both_days_and_day1_below_busy_threshold():
    readings: list[dict] = []
    # Quiet on both days (0 traffic) -> zero detections
    _add_series(readings, "MH0001-1", "MH0001", _dt(7, 8, 0), [0] * 6)
    _add_series(readings, "MH0001-1", "MH0001", _dt(8, 8, 0), [0] * 6)

    # Day 1 below busy threshold (10 MB < 50 MB), Day 2 = 0 for 6 slots -> near miss (Day 1 not busy enough)
    _add_series(readings, "MH0001-1", "MH0001", _dt(7, 10, 0), [10_000_000] * 6)
    _add_series(readings, "MH0001-1", "MH0001", _dt(8, 10, 0), [0] * 6)
    _add_series(readings, "MH0001-2", "MH0001", _dt(8, 10, 0), [100_000_000] * 6)

    res = _run_detect(readings, _two_cell_site_meta())
    assert len(res) == 1
    assert res[0].classification == "near_miss"
    assert "Day 1 not busy enough" in res[0].reason


def test_05_six_consecutive_qualifying_slots_confirms():
    readings: list[dict] = []
    _add_series(readings, "MH0001-1", "MH0001", _dt(7, 10, 0), [200_000_000] * 6)
    _add_series(readings, "MH0001-1", "MH0001", _dt(8, 10, 0), [1_000_000] * 6)
    _add_series(readings, "MH0001-2", "MH0001", _dt(8, 10, 0), [150_000_000] * 6)

    res = _run_detect(readings, _two_cell_site_meta())
    assert len(res) == 1
    assert res[0].classification == "confirmed"
    assert res[0].start == _dt(8, 10, 0)
    assert res[0].end == _dt(8, 10, 30)
    assert res[0].duration_minutes == 30
    assert res[0].consecutive_slots == 6


def test_06_five_consecutive_slots_is_near_miss():
    readings: list[dict] = []
    _add_series(readings, "MH0001-1", "MH0001", _dt(7, 10, 0), [200_000_000] * 5)
    _add_series(readings, "MH0001-1", "MH0001", _dt(8, 10, 0), [0] * 5)
    _add_series(readings, "MH0001-2", "MH0001", _dt(8, 10, 0), [150_000_000] * 5)

    res = _run_detect(readings, _two_cell_site_meta())
    assert len(res) == 1
    assert res[0].classification == "near_miss"
    assert res[0].consecutive_slots == 5
    assert "insufficient consecutive slots" in res[0].reason


def test_07_seven_or_more_consecutive_slots_confirms():
    readings: list[dict] = []
    _add_series(readings, "MH0001-1", "MH0001", _dt(7, 10, 0), [200_000_000] * 7)
    _add_series(readings, "MH0001-1", "MH0001", _dt(8, 10, 0), [0] * 7)
    _add_series(readings, "MH0001-2", "MH0001", _dt(8, 10, 0), [150_000_000] * 7)

    res = _run_detect(readings, _two_cell_site_meta())
    assert len(res) == 1
    assert res[0].classification == "confirmed"
    assert res[0].consecutive_slots == 7
    assert res[0].duration_minutes == 35


def test_08_missing_previous_slot_no_multi_slot_delta():
    # Slot at 10:00 exists, 10:05 is missing, 10:10 exists with +400MB -> 10:10 has valid_traffic=None
    readings = [
        {"cell_id": "MH0001-1", "site_id": "MH0001", "ts": _dt(8, 10, 0), "dl_bytes_total": 100, "avail_sec": 300, "rrc_conn": 1, "call_attempts": 1},
        {"cell_id": "MH0001-1", "site_id": "MH0001", "ts": _dt(8, 10, 10), "dl_bytes_total": 400_000_100, "avail_sec": 300, "rrc_conn": 1, "call_attempts": 1},
    ]
    traffic = compute_valid_five_minute_traffic(readings, slot_minutes=5)
    assert traffic["MH0001-1"][_dt(8, 10, 0)].valid_traffic_bytes is None
    assert traffic["MH0001-1"][_dt(8, 10, 10)].valid_traffic_bytes is None


def test_09_missing_day1_comparison_slot_breaks_sequence():
    readings: list[dict] = []
    # Day 1 missing slot 4 (index 3), so index 3 is absent and index 4 has no prev slot -> only 3 + 2 valid Day 1 slots
    _add_series(readings, "MH0001-1", "MH0001", _dt(7, 10, 0), [200_000_000, 200_000_000, 200_000_000, None, 200_000_000, 200_000_000, 200_000_000])
    _add_series(readings, "MH0001-1", "MH0001", _dt(8, 10, 0), [0] * 7)
    _add_series(readings, "MH0001-2", "MH0001", _dt(8, 10, 0), [150_000_000] * 7)

    res = _run_detect(readings, _two_cell_site_meta())
    assert all(c.classification == "near_miss" for c in res)
    assert [c.consecutive_slots for c in res] == [3, 2]


def test_10_avail_sec_not_300_breaks_sequence():
    readings: list[dict] = []
    _add_series(readings, "MH0001-1", "MH0001", _dt(7, 10, 0), [200_000_000] * 7)
    _add_series(
        readings,
        "MH0001-1",
        "MH0001",
        _dt(8, 10, 0),
        [0] * 7,
        avail_list=[300, 300, 300, 250, 300, 300, 300],
    )
    _add_series(readings, "MH0001-2", "MH0001", _dt(8, 10, 0), [150_000_000] * 7)

    res = _run_detect(readings, _two_cell_site_meta())
    assert len(res) == 2
    assert all(c.classification == "near_miss" and c.consecutive_slots == 3 for c in res)


def test_11_gap_in_day2_sequence_breaks_run_without_combining():
    readings: list[dict] = []
    _add_series(readings, "MH0001-1", "MH0001", _dt(7, 10, 0), [200_000_000] * 8)
    # 3 qualifying, 1 missing slot (index 3 -> index 4 also invalid traffic!), 3 qualifying -> 3 + 3, not 6
    _add_series(readings, "MH0001-1", "MH0001", _dt(8, 10, 0), [0, 0, 0, None, 0, 0, 0, 0])
    _add_series(readings, "MH0001-2", "MH0001", _dt(8, 10, 0), [150_000_000] * 8)

    res = _run_detect(readings, _two_cell_site_meta())
    assert all(c.classification == "near_miss" for c in res)
    assert [c.consecutive_slots for c in res] == [3, 3]


def test_12_and_13_quiet_peers_and_insufficient_peer_evidence():
    readings: list[dict] = []
    _add_series(readings, "MH0001-1", "MH0001", _dt(7, 10, 0), [200_000_000] * 6)
    _add_series(readings, "MH0001-1", "MH0001", _dt(8, 10, 0), [0] * 6)
    # Peer cell MH0001-2 is also quiet (1 MB < 25 MB peer threshold)
    _add_series(readings, "MH0001-2", "MH0001", _dt(8, 10, 0), [1_000_000] * 6)

    res = _run_detect(readings, _two_cell_site_meta())
    assert len(res) == 1
    assert res[0].classification == "near_miss"
    assert "insufficient peer activity" in res[0].reason

    # Single-cell site (0 peers) -> insufficient peer evidence -> near miss
    single_meta = {"MH0001-1": _build_cell_meta("MH0001-1", "MH0001")}
    res_no_peers = _run_detect(readings, single_meta)
    assert len(res_no_peers) == 1
    assert res_no_peers[0].classification == "near_miss"
    assert res_no_peers[0].peer_evidence["total_peers"] == 0


def test_14_and_15_decommissioned_exclusion_and_boundary():
    # Decommissioned at 10:25 -> only 5 slots (10:00..10:20) are before decommissioned_at -> near miss (5 < 6)
    readings: list[dict] = []
    _add_series(readings, "MH0001-1", "MH0001", _dt(7, 10, 0), [200_000_000] * 8)
    _add_series(readings, "MH0001-1", "MH0001", _dt(8, 10, 0), [0] * 8)
    _add_series(readings, "MH0001-2", "MH0001", _dt(8, 10, 0), [150_000_000] * 8)

    res_5 = _run_detect(readings, _two_cell_site_meta(decomm_at=_dt(8, 10, 25)))
    assert len(res_5) == 1
    assert res_5[0].classification == "near_miss"
    assert res_5[0].consecutive_slots == 5
    assert res_5[0].is_decommissioned is True

    # Decommissioned at 10:30 -> 6 slots (10:00..10:25) strictly before 10:30 -> confirmed [10:00, 10:30)
    res_6 = _run_detect(readings, _two_cell_site_meta(decomm_at=_dt(8, 10, 30)))
    assert len(res_6) == 1
    assert res_6[0].classification == "confirmed"
    assert res_6[0].consecutive_slots == 6
    assert res_6[0].end == _dt(8, 10, 30)


def test_16_and_17_evidence_preserved_and_multiple_windows_same_cell():
    readings: list[dict] = []
    # Two separate 6-slot windows on the same cell (10:00-10:30 and 12:00-12:30)
    _add_series(
        readings,
        "MH0001-1",
        "MH0001",
        _dt(7, 10, 0),
        [200_000_000] * 6,
        rrc_list=[30, 32, 34, 36, 38, 40],
        calls_list=[60, 62, 64, 66, 68, 70],
    )
    _add_series(
        readings,
        "MH0001-1",
        "MH0001",
        _dt(8, 10, 0),
        [0] * 6,
        rrc_list=[0, 0, 1, 0, 0, 0],
        calls_list=[0, 0, 0, 0, 0, 0],
    )
    _add_series(readings, "MH0001-2", "MH0001", _dt(8, 10, 0), [150_000_000] * 6)

    _add_series(readings, "MH0001-1", "MH0001", _dt(7, 12, 0), [250_000_000] * 6)
    _add_series(readings, "MH0001-1", "MH0001", _dt(8, 12, 0), [0] * 6)
    _add_series(readings, "MH0001-2", "MH0001", _dt(8, 12, 0), [180_000_000] * 6)

    res = _run_detect(readings, _two_cell_site_meta())
    assert len(res) == 2
    assert all(c.classification == "confirmed" for c in res)
    assert res[0].rrc_conn_evidence["day1_total"] == 210
    assert res[0].rrc_conn_evidence["day2_total"] == 1
    assert res[0].call_attempts_evidence["day1_total"] == 390
    assert res[0].call_attempts_evidence["day2_total"] == 0


def test_18_stage4_end_to_end_idempotency_and_stale_cleanup(tmp_path: Path):
    """Run Stages 1->4 on synthetic CSVs, verify MongoDB persistence, rerun idempotency, and stale removal."""
    cells_csv = tmp_path / "cells.csv"
    with open(cells_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["cell_id", "site_id", "cluster", "vendor", "band_mhz", "status", "decommissioned_at"])
        w.writerow(["MH0001-1", "MH0001", "CL-01", "ALPHA", 700, "active", ""])
        w.writerow(["MH0001-2", "MH0001", "CL-01", "ALPHA", 1800, "active", ""])

    maint_csv = tmp_path / "maintenance.csv"
    maint_csv.write_text("ticket,site_id,activity,start_ist,end_ist\n", encoding="utf-8")

    raw_readings: list[dict] = []
    _add_series(raw_readings, "MH0001-1", "MH0001", _dt(7, 10, 0), [200_000_000] * 6)
    _add_series(raw_readings, "MH0001-1", "MH0001", _dt(8, 10, 0), [0] * 6)
    _add_series(raw_readings, "MH0001-2", "MH0001", _dt(8, 10, 0), [150_000_000] * 6)

    kpi_csv = tmp_path / "kpi.csv"
    with open(kpi_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["ingest_seq", "ts", "cell_id", "dl_bytes_total", "prb_util", "rrc_conn", "drop_calls", "call_attempts", "avail_sec"])
        for seq, r in enumerate(sorted(raw_readings, key=lambda x: (x["ts"], x["cell_id"])), start=1):
            w.writerow([
                seq,
                r["ts"].strftime("%Y-%m-%dT%H:%M:%SZ"),
                r["cell_id"],
                r["dl_bytes_total"],
                "25.0",
                r["rrc_conn"],
                0,
                r["call_attempts"],
                r["avail_sec"],
            ])

    test_db = "digiplus_kpi_test_stage4"
    settings = Settings(
        mongo_db_name=test_db,
        workers=2,
        batch_size=5,
        queue_maxsize=4,
        kpi_csv_path=str(kpi_csv),
        cells_csv_path=str(cells_csv),
        maintenance_csv_path=str(maint_csv),
    )

    client = get_mongo_client(settings.mongo_uri)
    try:
        run_stage1_pipeline(settings, drop_readings=True)
        s2 = run_stage2_analytics(settings)
        s3 = run_stage3_incidents(settings)

        db = client[test_db]
        # Seed a stale detection to verify stale cleanup on Stage 4 run
        db["sleeping_cells"].insert_one({"_id": "STALE_CELL_WINDOW", "cell_id": "STALE"})

        res1 = run_stage4_sleeping_cells(settings, print_report=False)
        res2 = run_stage4_sleeping_cells(settings, print_report=False)

        assert res1.confirmed_cell_ids == ["MH0001-1"]
        assert len(res1.confirmed_windows) == 1
        assert res1.stale_removed_count == 1
        assert res2.confirmed_cell_ids == ["MH0001-1"]
        assert res2.stale_removed_count == 0
        assert db["sleeping_cells"].count_documents({}) == 1

        doc = db["sleeping_cells"].find_one({"cell_id": "MH0001-1"})
        assert doc is not None
        assert doc["duration_minutes"] == 30
        assert doc["consecutive_slots"] == 6
        assert "rrc_conn_evidence" in doc
        assert "call_attempts_evidence" in doc
        assert "peer_evidence" in doc
        assert "thresholds" in doc

        summary = db["analytics_summary"].find_one({"_id": "kpi_summary"})
        assert summary["total_traffic_gb"] == s2.total_traffic_gb
        assert summary["unplanned_incidents_count"] == s3.unplanned_incidents_count
        assert summary["sleeping_cell_ids"] == ["MH0001-1"]
        assert summary["sleeping_cells_csv"] == "MH0001-1"
    finally:
        client.drop_database(test_db)
        client.close()
