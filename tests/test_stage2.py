"""Stage 2 unit and integration tests for traffic deltas, PRB normalization, and MongoDB analytics."""

import csv
import math
from pathlib import Path

import pytest

from src.config import Settings
from src.metrics import (
    bytes_to_gb,
    calculate_traffic_delta,
    compute_mean_prb,
    normalize_prb,
)
from src.pipeline import run_stage1_pipeline
from src.stage2_processor import run_stage2_analytics
from src.storage import get_mongo_client


def test_first_reading_produces_zero_traffic():
    assert calculate_traffic_delta(1000, None) == 0
    assert calculate_traffic_delta(0, None) == 0


def test_normal_counter_increment_and_equal_counter():
    assert calculate_traffic_delta(1500, 1000) == 500
    assert calculate_traffic_delta(2000, 1500) == 500
    assert calculate_traffic_delta(2000, 2000) == 0


def test_counter_restart():
    assert calculate_traffic_delta(300, 2000) == 300
    assert calculate_traffic_delta(0, 2000) == 0


def test_multiple_counter_restarts_sequence():
    counters = [1000, 1500, 2000, 300, 800, 100, 450]
    expected = [0, 500, 500, 300, 500, 100, 350]

    prev = None
    actual = []
    for current in counters:
        actual.append(calculate_traffic_delta(current, prev))
        prev = current

    assert actual == expected


def test_negative_counter_raises():
    with pytest.raises(ValueError):
        calculate_traffic_delta(-1, None)
    with pytest.raises(ValueError):
        calculate_traffic_delta(100, -5)


def test_prb_vendor_normalization_and_validation():
    assert normalize_prb(75.5, "ALPHA") == 75.5
    assert normalize_prb(62.3, "BRAVO") == 62.3
    assert normalize_prb(0.755, "CHARLIE") == pytest.approx(75.5)
    assert normalize_prb(0.995, "CHARLIE") == pytest.approx(99.5)
    assert normalize_prb(None, "ALPHA") is None
    assert normalize_prb(None, "CHARLIE") is None

    with pytest.raises(ValueError, match="Unsupported vendor"):
        normalize_prb(50.0, "DELTA")
    with pytest.raises(ValueError, match="CHARLIE"):
        normalize_prb(12.5, "CHARLIE")
    with pytest.raises(ValueError, match="ALPHA"):
        normalize_prb(105.0, "ALPHA")
    with pytest.raises(ValueError, match="finite"):
        normalize_prb(math.nan, "ALPHA")


def test_mean_prb_and_bytes_to_gb_aggregation():
    # Empty PRB excluded: only 3 valid readings (75.5, 62.3, 75.5) -> mean = 71.10
    prbs = [
        normalize_prb(75.5, "ALPHA"),
        normalize_prb(62.3, "BRAVO"),
        normalize_prb(0.755, "CHARLIE"),
        normalize_prb(None, "ALPHA"),
    ]
    valid = [p for p in prbs if p is not None]
    assert len(valid) == 3
    assert compute_mean_prb(sum(valid), len(valid)) == 71.1
    assert compute_mean_prb(0.0, 0) == 0.0

    # 1 GB = 1,000,000,000 bytes
    assert bytes_to_gb(1_234_999_999) == 1.23
    assert bytes_to_gb(1_235_000_001) == 1.24


def test_stage2_end_to_end_independent_cells_decommissioned_and_idempotent(tmp_path: Path):
    """Verify independent cell counters, PRB exclusion, decommissioned retention, and rerun idempotency."""
    cells_csv = tmp_path / "cells.csv"
    with open(cells_csv, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(
            ["cell_id", "site_id", "cluster", "vendor", "band_mhz", "status", "decommissioned_at"]
        )
        writer.writerow(["MH0001-1", "MH0001", "CL-01", "ALPHA", 700, "active", ""])
        writer.writerow(["MH0002-1", "MH0002", "CL-01", "CHARLIE", 700, "decommissioned", "2026-12-07T00:05:00Z"])
        writer.writerow(["MH0003-1", "MH0003", "CL-01", "BRAVO", 700, "active", ""])

    kpi_csv = tmp_path / "kpi.csv"
    # Hand-crafted dataset:
    # MH0001-1 (ALPHA):
    #   00:00 counter=1_000_000_000 -> delta=0, prb=80.0
    #   00:05 counter=1_500_000_000 -> delta=500_000_000, prb=None (excluded)
    #   00:10 counter=200_000_000 (restart!) -> delta=200_000_000, prb=60.0
    # MH0002-1 (CHARLIE, decommissioned at 00:05 - readings must NOT be discarded!):
    #   00:00 counter=500_000_000 -> delta=0, prb=0.50 -> 50.0
    #   00:05 counter=900_000_000 -> delta=400_000_000, prb=0.70 -> 70.0
    # MH0003-1 (BRAVO):
    #   00:00 counter=300_000_000 -> delta=0, prb=40.0
    #   00:05 counter=700_000_000 -> delta=400_000_000, prb=50.0
    #
    # Independent totals:
    #   total_traffic_bytes = 500M + 200M + 400M + 400M = 1,500,000,000 = 1.50 GB
    #   valid PRBs = [80.0, 60.0, 50.0, 70.0, 40.0, 50.0] -> sum=350.0, count=6 -> mean=58.33
    rows = [
        [1, "2026-12-07T00:00:00Z", "MH0001-1", 1_000_000_000, "80.0", 5, 0, 10, 300],
        [2, "2026-12-07T00:00:00Z", "MH0002-1", 500_000_000, "0.50", 3, 0, 6, 300],
        [3, "2026-12-07T00:00:00Z", "MH0003-1", 300_000_000, "40.0", 2, 0, 4, 300],
        [4, "2026-12-07T00:05:00Z", "MH0001-1", 1_500_000_000, "", 4, 0, 8, 300],
        [5, "2026-12-07T00:05:00Z", "MH0002-1", 900_000_000, "0.70", 3, 0, 6, 300],
        [6, "2026-12-07T00:05:00Z", "MH0003-1", 700_000_000, "50.0", 2, 0, 4, 300],
        [7, "2026-12-07T00:10:00Z", "MH0001-1", 200_000_000, "60.0", 4, 0, 8, 300],
    ]
    with open(kpi_csv, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "ingest_seq",
                "ts",
                "cell_id",
                "dl_bytes_total",
                "prb_util",
                "rrc_conn",
                "drop_calls",
                "call_attempts",
                "avail_sec",
            ]
        )
        writer.writerows(rows)

    test_db = "digiplus_kpi_test_stage2"
    settings = Settings(
        mongo_db_name=test_db,
        workers=2,
        batch_size=3,
        queue_maxsize=4,
        kpi_csv_path=str(kpi_csv),
        cells_csv_path=str(cells_csv),
    )

    client = get_mongo_client(settings.mongo_uri)
    try:
        run_stage1_pipeline(settings, drop_readings=True)

        res1 = run_stage2_analytics(settings, bulk_batch_size=3)
        res2 = run_stage2_analytics(settings, bulk_batch_size=3)

        assert res1.readings_processed == 7
        assert res1.prb_readings_included == 6
        assert res1.counter_restarts == 1
        assert res1.total_traffic_bytes == 1_500_000_000
        assert res1.total_traffic_gb == 1.5
        assert res1.mean_prb == 58.33

        # Running Stage 2 twice produces identical metrics and DB state
        assert res2.readings_processed == res1.readings_processed
        assert res2.prb_readings_included == res1.prb_readings_included
        assert res2.total_traffic_bytes == res1.total_traffic_bytes
        assert res2.total_traffic_gb == res1.total_traffic_gb
        assert res2.mean_prb == res1.mean_prb

        # Verify persisted summary document and preserved original fields
        db = client[test_db]
        summary = db["analytics_summary"].find_one({"_id": "kpi_summary"})
        assert summary is not None
        assert summary["total_traffic_bytes"] == 1_500_000_000
        assert summary["total_traffic_gb"] == 1.5
        assert summary["mean_prb"] == 58.33
        assert summary["readings_processed"] == 7
        assert summary["prb_readings_included"] == 6

        # Verify empty PRB reading retained prb_util_raw=None and normalized_prb=None
        empty_prb_doc = db["readings"].find_one(
            {"cell_id": "MH0001-1", "ingest_seq": 4}
        )
        assert empty_prb_doc is not None
        assert empty_prb_doc["prb_util_raw"] is None
        assert empty_prb_doc["normalized_prb"] is None
        assert empty_prb_doc["traffic_bytes"] == 500_000_000
        assert empty_prb_doc["dl_bytes_total"] == 1_500_000_000
    finally:
        client.drop_database(test_db)
        client.close()
