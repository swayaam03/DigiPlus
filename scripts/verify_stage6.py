"""Stage 6 validation and benchmarking script on the real dataset.

Runs:
1. 1-worker vs 4-worker full Stages 1-4 comparison on isolated databases with canonical SHA-256 checks.
2. Idempotency rerun validation (Stages 1-4 without dropping collections) with before/after hashes.
3. Repeated performance timings (median) and live FastAPI TestClient endpoint latency/size measurements.
"""

import hashlib
import json
import os
import platform
import statistics
import sys
import time
from pathlib import Path

from fastapi.testclient import TestClient
from pymongo import ASCENDING

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from api.main import create_app
from api.routes import get_cell_meta, get_db
from api.services import get_data_gaps, get_heatmap, get_incidents, get_sleeping_cells, get_summary
from src.config import Settings, get_settings
from src.metadata import load_cell_metadata
from src.pipeline import run_stage1_pipeline
from src.stage2_processor import run_stage2_analytics
from src.stage3_processor import run_stage3_incidents
from src.stage4_processor import run_stage4_sleeping_cells
from src.storage import get_mongo_client


def _canonical_json(obj) -> str:
    return json.dumps(obj, sort_keys=True, default=str, separators=(",", ":"))


def _hash_cursor(cursor, exclude_keys: set[str]) -> tuple[int, str]:
    hasher = hashlib.sha256()
    count = 0
    for doc in cursor:
        count += 1
        cleaned = {k: v for k, v in doc.items() if k not in exclude_keys}
        hasher.update(_canonical_json(cleaned).encode("utf-8"))
        hasher.update(b"\n")
    return count, hasher.hexdigest()


def snapshot_db_state(db, cell_meta) -> dict:
    """Capture canonical counts, metrics, and SHA-256 hashes for all collections and API outputs."""
    readings_count, readings_hash = _hash_cursor(
        db["readings"].find({}, {"_id": 0}).sort([("cell_id", ASCENDING), ("ts", ASCENDING)]).batch_size(5000),
        exclude_keys=set(),
    )
    inc_count, inc_hash = _hash_cursor(
        db["incidents"].find({}, {"_id": 0}).sort([("incident_id", ASCENDING)]),
        exclude_keys={"created_at", "updated_at"},
    )
    sc_count, sc_hash = _hash_cursor(
        db["sleeping_cells"].find({}).sort([("_id", ASCENDING)]),
        exclude_keys={"created_at", "updated_at"},
    )

    summary = get_summary(db).model_dump()
    summary.pop("last_updated_utc", None)

    incidents_resp = get_incidents(db).model_dump()
    sleeping_resp = get_sleeping_cells(db).model_dump()
    gaps_resp = get_data_gaps(db, cell_meta).model_dump()
    heatmap_resp = get_heatmap(db, cell_meta).model_dump()

    return {
        "readings_count": readings_count,
        "readings_hash": readings_hash,
        "incidents_count": inc_count,
        "incidents_hash": inc_hash,
        "sleeping_windows_count": sc_count,
        "sleeping_hash": sc_hash,
        "summary": summary,
        "summary_hash": hashlib.sha256(_canonical_json(summary).encode("utf-8")).hexdigest(),
        "incidents_api_hash": hashlib.sha256(_canonical_json(incidents_resp).encode("utf-8")).hexdigest(),
        "sleeping_api_hash": hashlib.sha256(_canonical_json(sleeping_resp).encode("utf-8")).hexdigest(),
        "gaps_api": gaps_resp,
        "gaps_api_hash": hashlib.sha256(_canonical_json(gaps_resp).encode("utf-8")).hexdigest(),
        "heatmap_hash": hashlib.sha256(_canonical_json(heatmap_resp).encode("utf-8")).hexdigest(),
    }


def run_full_isolated(settings: Settings, workers: int, db_name: str, drop_readings: bool) -> tuple[dict, dict]:
    """Run Stages 1-4 on an isolated DB and return (timings, snapshot)."""
    run_settings = settings.model_copy(update={"workers": workers, "mongo_db_name": db_name})
    t0 = time.perf_counter()
    s1 = run_stage1_pipeline(run_settings, drop_readings=drop_readings)
    s2 = run_stage2_analytics(run_settings)
    s3 = run_stage3_incidents(run_settings)
    s4 = run_stage4_sleeping_cells(run_settings, print_report=False)
    total = time.perf_counter() - t0

    timings = {
        "stage1_s": s1.elapsed_seconds,
        "stage1_rps": s1.rows_per_second,
        "stage2_s": s2.elapsed_seconds,
        "stage3_s": s3.elapsed_seconds,
        "stage4_s": s4.elapsed_seconds,
        "total_s": total,
        "raw_rows": s1.raw_rows_read,
        "clean_rows": s1.db_clean_count,
    }

    cell_meta = load_cell_metadata(run_settings.cells_csv_path)
    client = get_mongo_client(run_settings.mongo_uri)
    try:
        snap = snapshot_db_state(client[db_name], cell_meta)
    finally:
        client.close()

    return timings, snap


def measure_api_endpoints(settings: Settings) -> list[dict]:
    """Measure latency and payload size for / and all 5 /api/* endpoints on production DB."""
    client = get_mongo_client(settings.mongo_uri)
    cell_meta = load_cell_metadata(settings.cells_csv_path)
    app = create_app()
    app.dependency_overrides[get_db] = lambda: client[settings.mongo_db_name]
    app.dependency_overrides[get_cell_meta] = lambda: cell_meta

    endpoints = ["/", "/api/summary", "/api/incidents", "/api/sleeping-cells", "/api/data-gaps", "/api/heatmap"]
    results = []
    try:
        tc = TestClient(app)
        for path in endpoints:
            latencies_ms = []
            payload_bytes = 0
            status_code = 0
            for _ in range(3):
                t0 = time.perf_counter()
                resp = tc.get(path)
                latencies_ms.append((time.perf_counter() - t0) * 1000.0)
                payload_bytes = len(resp.content)
                status_code = resp.status_code
            results.append(
                {
                    "endpoint": path,
                    "status": status_code,
                    "median_ms": round(statistics.median(latencies_ms), 2),
                    "min_ms": round(min(latencies_ms), 2),
                    "max_ms": round(max(latencies_ms), 2),
                    "payload_bytes": payload_bytes,
                }
            )
    finally:
        client.close()
    return results


def main() -> None:
    settings = get_settings()
    client = get_mongo_client(settings.mongo_uri)
    mongo_version = client.server_info()["version"]
    db_w1 = "digiplus_stage6_w1"
    db_w4 = "digiplus_stage6_w4"

    try:
        client.drop_database(db_w1)
        client.drop_database(db_w4)

        print("=== Environment ===")
        print(f"Python: {platform.python_version()} ({platform.machine()})")
        print(f"CPU cores: {os.cpu_count()}")
        print(f"MongoDB: {mongo_version}")

        # 1. Clean 1-worker run
        t_w1, snap_w1 = run_full_isolated(settings, workers=1, db_name=db_w1, drop_readings=True)

        # 2. Clean 4-worker run (2 repetitions for median)
        t_w4_r1, snap_w4_r1 = run_full_isolated(settings, workers=4, db_name=db_w4, drop_readings=True)
        client.drop_database(db_w4)
        t_w4_r2, snap_w4_r2 = run_full_isolated(settings, workers=4, db_name=db_w4, drop_readings=True)

        # 3. Idempotent rerun on db_w4 WITHOUT dropping collections
        t_w4_idem, snap_w4_idem = run_full_isolated(settings, workers=4, db_name=db_w4, drop_readings=False)

        # Verify 1-worker vs 4-worker canonical equality
        hashes_to_check = [
            "readings_hash",
            "incidents_hash",
            "sleeping_hash",
            "summary_hash",
            "incidents_api_hash",
            "sleeping_api_hash",
            "gaps_api_hash",
            "heatmap_hash",
        ]
        print("\n=== 1-Worker vs 4-Worker Canonical Comparison ===")
        for key in hashes_to_check:
            match = snap_w1[key] == snap_w4_r2[key]
            print(f"{key:22s}: match={match} ({snap_w1[key][:12]} vs {snap_w4_r2[key][:12]})")
            assert match, f"Mismatch on {key}"

        print("\n=== Idempotency Rerun (4 workers, no drop) Canonical Comparison ===")
        for key in hashes_to_check:
            match = snap_w4_r2[key] == snap_w4_idem[key]
            print(f"{key:22s}: match={match} ({snap_w4_r2[key][:12]} vs {snap_w4_idem[key][:12]})")
            assert match, f"Idempotency mismatch on {key}"

        print("\n=== Pipeline Timings (Real Dataset: 279,007 raw -> 273,563 clean) ===")
        print(f"1-worker clean run: {json.dumps(t_w1)}")
        print(f"4-worker clean run 1: {json.dumps(t_w4_r1)}")
        print(f"4-worker clean run 2: {json.dumps(t_w4_r2)}")
        print(f"4-worker idempotent rerun (warm): {json.dumps(t_w4_idem)}")

        med_s1 = statistics.median([t_w4_r1["stage1_s"], t_w4_r2["stage1_s"]])
        med_s2 = statistics.median([t_w4_r1["stage2_s"], t_w4_r2["stage2_s"]])
        med_s3 = statistics.median([t_w4_r1["stage3_s"], t_w4_r2["stage3_s"]])
        med_s4 = statistics.median([t_w4_r1["stage4_s"], t_w4_r2["stage4_s"]])
        med_tot = statistics.median([t_w4_r1["total_s"], t_w4_r2["total_s"]])
        print(
            f"4-worker clean median: S1={med_s1:.2f}s ({279007/med_s1:.1f} raw rows/s, {273563/med_s1:.1f} clean rows/s), "
            f"S2={med_s2:.2f}s ({273563/med_s2:.1f} rows/s), S3={med_s3:.2f}s ({273563/med_s3:.1f} rows/s), "
            f"S4={med_s4:.2f}s ({273563/med_s4:.1f} rows/s), Total={med_tot:.2f}s"
        )

        # 4. API benchmark on production DB
        api_stats = measure_api_endpoints(settings)
        print("\n=== API Endpoint Benchmarks (3-run median) ===")
        for row in api_stats:
            print(f"  {row['endpoint']:20s} status={row['status']} median={row['median_ms']:7.2f}ms payload={row['payload_bytes']:,} bytes")

        # 5. Print summary table metrics for report
        print("\n=== Summary Metrics Snapshot ===")
        print(json.dumps(snap_w4_r2["summary"], indent=2))
        print("gaps:", json.dumps(snap_w4_r2["gaps_api"], indent=2))
    finally:
        client.drop_database(db_w1)
        client.drop_database(db_w4)
        client.close()


if __name__ == "__main__":
    main()
