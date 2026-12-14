"""Stage 6 regression tests: worker failure recovery, run_all abort behavior, and end-to-end canonical idempotency."""

import csv
import hashlib
import json
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from src.config import Settings
from src.pipeline import run_stage1_pipeline
from src.stage2_processor import run_stage2_analytics
from src.stage3_processor import run_stage3_incidents
from src.stage4_processor import run_stage4_sleeping_cells
from src.storage import get_mongo_client
from api.services import get_data_gaps, get_heatmap, get_incidents, get_sleeping_cells, get_summary
from src.metadata import load_cell_metadata


def _crashing_worker(*args, **kwargs):
    """Top-level picklable worker stub that immediately fails with non-zero exit."""
    raise RuntimeError("Simulated worker crash")


def test_pipeline_aborts_cleanly_when_worker_crashes(tmp_path: Path):
    """Regression test: a crashed worker must raise RuntimeError promptly without hanging."""
    cells_csv = tmp_path / "cells.csv"
    cells_csv.write_text(
        "cell_id,site_id,cluster,vendor,band_mhz,status,decommissioned_at\n"
        "MH0001-1,MH0001,CL-01,ALPHA,700,active,\n",
        encoding="utf-8",
    )
    kpi_csv = tmp_path / "kpi.csv"
    with open(kpi_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["ingest_seq", "ts", "cell_id", "dl_bytes_total", "prb_util", "rrc_conn", "drop_calls", "call_attempts", "avail_sec"])
        for i in range(1, 30):
            w.writerow([i, f"2026-12-07T00:{(i % 12) * 5:02d}:00Z", "MH0001-1", 1000 * i, "10.0", 1, 0, 1, 300])

    test_db = "digiplus_kpi_test_stage6_crash"
    settings = Settings(
        mongo_db_name=test_db,
        workers=1,
        batch_size=2,
        queue_maxsize=1,
        kpi_csv_path=str(kpi_csv),
        cells_csv_path=str(cells_csv),
    )

    client = get_mongo_client(settings.mongo_uri)
    try:
        with patch("src.pipeline.worker_process", _crashing_worker):
            with pytest.raises(RuntimeError, match="Worker|unexpectedly|non-zero"):
                run_stage1_pipeline(settings, drop_readings=True)
    finally:
        client.drop_database(test_db)
        client.close()


def test_run_all_stops_on_stage_failure(tmp_path: Path, monkeypatch):
    """Verify run_all.py exits with code 1 and does not run later stages if Stage 1 fails."""
    import run_all

    missing_csv = str(tmp_path / "does_not_exist.csv")
    monkeypatch.setenv("KPI_CSV_PATH", missing_csv)
    monkeypatch.setenv("MONGO_DB_NAME", "digiplus_kpi_test_stage6_abort")
    monkeypatch.setattr(sys, "argv", ["run_all.py"])

    called = {"stage2": False}

    def _fail_if_called(*args, **kwargs):
        called["stage2"] = True

    monkeypatch.setattr(run_all, "run_stage2_analytics", _fail_if_called)
    exit_code = run_all.main()
    assert exit_code == 1
    assert called["stage2"] is False


def test_full_stages_1_to_5_canonical_1_vs_4_and_idempotency(tmp_path: Path):
    """Canonical hash parity between 1 worker, 4 workers, and idempotent rerun across Stages 1-5."""
    cells_csv = tmp_path / "cells.csv"
    with open(cells_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["cell_id", "site_id", "cluster", "vendor", "band_mhz", "status", "decommissioned_at"])
        for s in range(1, 5):
            site = f"MH000{s}"
            w.writerow([f"{site}-1", site, "CL-01", "ALPHA", 700, "active", ""])
            w.writerow([f"{site}-2", site, "CL-01", "CHARLIE", 1800, "active", ""])

    maint_csv = tmp_path / "maintenance.csv"
    maint_csv.write_text(
        "ticket,site_id,activity,start_ist,end_ist\n"
        "CHG-1,MH0002,Upgrade,2026-12-07 06:30,2026-12-07 07:30\n",
        encoding="utf-8",
    )

    kpi_csv = tmp_path / "kpi.csv"
    rows = []
    seq = 1
    # Build 2 days of minimal slots + incident + sleeping cell + data gap
    # MH0001-1 down at 00:00, 00:05 (unplanned)
    rows.append([seq, "2026-12-07T00:00:00Z", "MH0001-1", 1000, "10.0", 5, 0, 10, 0]); seq += 1
    rows.append([seq, "2026-12-07T00:05:00Z", "MH0001-1", 1000, "10.0", 5, 0, 10, 0]); seq += 1
    # Duplicate with higher seq
    rows.append([seq + 50, "2026-12-07T00:05:00Z", "MH0001-1", 1500, "12.0", 5, 0, 10, 0])
    # MH0002-1 planned outage at 01:00, 01:05 UTC (inside 06:30-07:30 IST)
    rows.append([seq, "2026-12-07T01:00:00Z", "MH0002-1", 2000, "15.0", 1, 0, 2, 0]); seq += 1
    rows.append([seq, "2026-12-07T01:05:00Z", "MH0002-1", 2000, "15.0", 1, 0, 2, 0]); seq += 1
    # MH0003-2 (CHARLIE) counter restart
    rows.append([seq, "2026-12-07T02:00:00Z", "MH0003-2", 500_000_000, "0.40", 3, 0, 6, 300]); seq += 1
    rows.append([seq, "2026-12-07T02:05:00Z", "MH0003-2", 100_000_000, "0.50", 3, 0, 6, 300]); seq += 1
    rows = sorted(rows, key=lambda r: r[0])

    with open(kpi_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["ingest_seq", "ts", "cell_id", "dl_bytes_total", "prb_util", "rrc_conn", "drop_calls", "call_attempts", "avail_sec"])
        w.writerows(rows)

    db1 = "digiplus_kpi_test_stage6_w1"
    db4 = "digiplus_kpi_test_stage6_w4"
    client = get_mongo_client("mongodb://localhost:27017")
    meta = load_cell_metadata(cells_csv)

    def _run_and_hash(db_name: str, workers: int, drop: bool) -> str:
        st = Settings(
            mongo_db_name=db_name,
            workers=workers,
            batch_size=2,
            queue_maxsize=4,
            kpi_csv_path=str(kpi_csv),
            cells_csv_path=str(cells_csv),
            maintenance_csv_path=str(maint_csv),
        )
        run_stage1_pipeline(st, drop_readings=drop)
        run_stage2_analytics(st)
        run_stage3_incidents(st)
        run_stage4_sleeping_cells(st, print_report=False)

        db = client[db_name]
        summary = get_summary(db).model_dump()
        summary.pop("last_updated_utc", None)
        payload = {
            "summary": summary,
            "incidents": get_incidents(db).model_dump(),
            "sleeping": get_sleeping_cells(db).model_dump(),
            "gaps": get_data_gaps(db, meta).model_dump(),
            "heatmap": get_heatmap(db, meta).model_dump(),
        }
        return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode("utf-8")).hexdigest()

    try:
        client.drop_database(db1)
        client.drop_database(db4)
        h_w1 = _run_and_hash(db1, workers=1, drop=True)
        h_w4 = _run_and_hash(db4, workers=4, drop=True)
        h_w4_idem = _run_and_hash(db4, workers=4, drop=False)
        assert h_w1 == h_w4 == h_w4_idem
    finally:
        client.drop_database(db1)
        client.drop_database(db4)
        client.close()
