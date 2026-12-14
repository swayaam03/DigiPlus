"""Stage 1 unit and integration tests for reader, router, deduplicator, and MongoDB workers."""

import csv
from datetime import datetime, timezone
from pathlib import Path

import pytest

from src.config import Settings
from src.deduplicator import SlotBuffer, is_slot_finalized, resolve_duplicate
from src.metadata import load_cell_metadata
from src.models import CellMetadata, CleanReading, parse_utc_timestamp
from src.pipeline import run_stage1_pipeline
from src.reader import stream_kpi_readings
from src.router import route_site_to_worker
from src.storage import get_mongo_client


def _make_reading(
    cell_id: str = "MH1000-1",
    site_id: str = "MH1000",
    ts_str: str = "2026-12-07T00:00:00Z",
    ingest_seq: int = 1,
    dl_bytes_total: int = 1000,
    prb_util_raw: float | None = 12.5,
) -> CleanReading:
    return CleanReading(
        ingest_seq=ingest_seq,
        ts=parse_utc_timestamp(ts_str),
        cell_id=cell_id,
        site_id=site_id,
        cluster="CL-01",
        vendor="ALPHA",
        band_mhz=700,
        dl_bytes_total=dl_bytes_total,
        prb_util_raw=prb_util_raw,
        rrc_conn=5,
        drop_calls=0,
        call_attempts=10,
        avail_sec=300,
    )


def test_resolve_duplicate_keeps_highest_ingest_seq():
    older = _make_reading(ingest_seq=100, dl_bytes_total=500)
    newer = _make_reading(ingest_seq=200, dl_bytes_total=900)

    assert resolve_duplicate(None, older) is older
    assert resolve_duplicate(older, newer) is newer
    assert resolve_duplicate(newer, older) is newer


def test_is_slot_finalized_two_hour_boundary():
    slot = datetime(2026, 12, 7, 0, 0, tzinfo=timezone.utc)
    at_1h55m = datetime(2026, 12, 7, 1, 55, tzinfo=timezone.utc)
    at_2h00m = datetime(2026, 12, 7, 2, 0, tzinfo=timezone.utc)
    at_2h05m = datetime(2026, 12, 7, 2, 5, tzinfo=timezone.utc)

    assert is_slot_finalized(slot, at_1h55m, 7200) is False
    assert is_slot_finalized(slot, at_2h00m, 7200) is False
    assert is_slot_finalized(slot, at_2h05m, 7200) is True


def test_slot_buffer_late_arrival_dedup_and_eof_flush():
    buf = SlotBuffer(watermark_seconds=7200)

    # Initial 00:00 reading
    buf.add(_make_reading(ts_str="2026-12-07T00:00:00Z", ingest_seq=10, dl_bytes_total=111))
    # Stream advances to 01:55 (still within 2h watermark)
    buf.add(_make_reading(ts_str="2026-12-07T01:55:00Z", ingest_seq=20, dl_bytes_total=222))
    assert buf.pop_finalized() == []

    # Late duplicate for 00:00 arrives at 01:55 with higher ingest_seq -> replaces 111 with 999
    buf.add(_make_reading(ts_str="2026-12-07T00:00:00Z", ingest_seq=30, dl_bytes_total=999))
    assert buf.duplicates_resolved == 1
    assert buf.pop_finalized() == []

    # Stream advances to 02:05 -> 00:00 is now > 2h old and must finalize with 999
    buf.add(_make_reading(ts_str="2026-12-07T02:05:00Z", ingest_seq=40, dl_bytes_total=333))
    ready = buf.pop_finalized()
    assert len(ready) == 1
    assert ready[0].ts == parse_utc_timestamp("2026-12-07T00:00:00Z")
    assert ready[0].dl_bytes_total == 999

    # EOF flush returns remaining slots in chronological order
    remaining = buf.pop_finalized(flush_all=True)
    assert [r.ts for r in remaining] == [
        parse_utc_timestamp("2026-12-07T01:55:00Z"),
        parse_utc_timestamp("2026-12-07T02:05:00Z"),
    ]


def test_site_router_is_deterministic():
    for num_workers in (1, 2, 4, 8):
        w_a = route_site_to_worker("MH2783", num_workers)
        w_b = route_site_to_worker("MH2783", num_workers)
        assert w_a == w_b
        assert 0 <= w_a < num_workers


def test_stream_reader_parses_empty_prb_and_rejects_unknown_cell(tmp_path: Path):
    cells_csv = tmp_path / "cells.csv"
    cells_csv.write_text(
        "cell_id,site_id,cluster,vendor,band_mhz,status,decommissioned_at\n"
        "MH1000-1,MH1000,CL-01,ALPHA,700,active,\n",
        encoding="utf-8",
    )
    kpi_csv = tmp_path / "kpi.csv"
    kpi_csv.write_text(
        "ingest_seq,ts,cell_id,dl_bytes_total,prb_util,rrc_conn,drop_calls,call_attempts,avail_sec\n"
        "1,2026-12-07T00:00:00Z,MH1000-1,1000,,5,0,10,300\n",
        encoding="utf-8",
    )

    lookup = load_cell_metadata(cells_csv)
    rows = list(stream_kpi_readings(kpi_csv, lookup))
    assert len(rows) == 1
    assert rows[0].prb_util_raw is None
    assert rows[0].site_id == "MH1000"

    bad_kpi = tmp_path / "bad_kpi.csv"
    bad_kpi.write_text(
        "ingest_seq,ts,cell_id,dl_bytes_total,prb_util,rrc_conn,drop_calls,call_attempts,avail_sec\n"
        "1,2026-12-07T00:00:00Z,UNKNOWN-1,1000,10.0,5,0,10,300\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Unknown cell_id"):
        list(stream_kpi_readings(bad_kpi, lookup))


def test_pipeline_1_vs_4_workers_and_idempotency(tmp_path: Path):
    """Run full multiprocessing + MongoDB flow with 1 and 4 workers on synthetic data."""
    cells_csv = tmp_path / "cells.csv"
    with open(cells_csv, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["cell_id", "site_id", "cluster", "vendor", "band_mhz", "status", "decommissioned_at"])
        for i in range(1, 7):
            site = f"MH000{i}"
            writer.writerow([f"{site}-1", site, "CL-01", "ALPHA", 700, "active", ""])
            writer.writerow([f"{site}-2", site, "CL-01", "CHARLIE", 1800, "active", ""])

    kpi_csv = tmp_path / "kpi.csv"
    rows = [
        # Slot 00:00 across sites
        [1, "2026-12-07T00:00:00Z", "MH0001-1", 100, "10.5", 2, 0, 4, 300],
        [2, "2026-12-07T00:00:00Z", "MH0002-2", 200, "0.25", 3, 0, 5, 300],
        [3, "2026-12-07T00:00:00Z", "MH0003-1", 300, "", 1, 0, 2, 0],
        [4, "2026-12-07T00:00:00Z", "MH0004-1", 400, "5.0", 1, 0, 2, 300],
        # Advance to 01:55
        [5, "2026-12-07T01:55:00Z", "MH0001-1", 500, "12.0", 2, 0, 4, 300],
        [6, "2026-12-07T01:55:00Z", "MH0002-2", 600, "0.30", 3, 0, 5, 300],
        # Late duplicate for MH0001-1 at 00:00 (must win over seq 1)
        [7, "2026-12-07T00:00:00Z", "MH0001-1", 999, "11.5", 2, 0, 4, 300],
        # Advance past 2h watermark (02:05) to trigger mid-stream finalization
        [8, "2026-12-07T02:05:00Z", "MH0001-1", 1100, "14.0", 2, 0, 4, 300],
        [9, "2026-12-07T02:05:00Z", "MH0005-1", 1200, "9.0", 2, 0, 4, 300],
        [10, "2026-12-07T02:05:00Z", "MH0006-2", 1300, "0.15", 2, 0, 4, 300],
    ]
    with open(kpi_csv, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(
            ["ingest_seq", "ts", "cell_id", "dl_bytes_total", "prb_util", "rrc_conn", "drop_calls", "call_attempts", "avail_sec"]
        )
        writer.writerows(rows)

    db_1 = "digiplus_kpi_test_w1"
    db_4 = "digiplus_kpi_test_w4"
    client = get_mongo_client("mongodb://localhost:27017")
    try:
        res_1 = run_stage1_pipeline(
            Settings(
                mongo_db_name=db_1,
                workers=1,
                batch_size=3,
                queue_maxsize=4,
                kpi_csv_path=str(kpi_csv),
                cells_csv_path=str(cells_csv),
            ),
            drop_readings=True,
        )
        res_4 = run_stage1_pipeline(
            Settings(
                mongo_db_name=db_4,
                workers=4,
                batch_size=3,
                queue_maxsize=4,
                kpi_csv_path=str(kpi_csv),
                cells_csv_path=str(cells_csv),
            ),
            drop_readings=True,
        )
        # Idempotent rerun on db_4 without dropping
        res_4_rerun = run_stage1_pipeline(
            Settings(
                mongo_db_name=db_4,
                workers=4,
                batch_size=3,
                queue_maxsize=4,
                kpi_csv_path=str(kpi_csv),
                cells_csv_path=str(cells_csv),
            ),
            drop_readings=False,
        )

        assert res_1.raw_rows_read == 10
        assert res_1.duplicates_resolved == 1
        assert res_1.db_clean_count == 9
        assert res_4.db_clean_count == 9
        assert res_4_rerun.db_clean_count == 9

        docs_1 = list(client[db_1]["readings"].find({}, {"_id": 0}).sort([("cell_id", 1), ("ts", 1)]))
        docs_4 = list(client[db_4]["readings"].find({}, {"_id": 0}).sort([("cell_id", 1), ("ts", 1)]))
        assert docs_1 == docs_4

        # Verify late duplicate won
        mh1_00 = next(
            d for d in docs_4 if d["cell_id"] == "MH0001-1" and d["ts"].replace(tzinfo=timezone.utc) == parse_utc_timestamp("2026-12-07T00:00:00Z")
        )
        assert mh1_00["ingest_seq"] == 7
        assert mh1_00["dl_bytes_total"] == 999
    finally:
        client.drop_database(db_1)
        client.drop_database(db_4)
        client.close()
