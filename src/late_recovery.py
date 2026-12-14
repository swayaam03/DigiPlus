"""Authorised late-row recovery (Change Request A6) with R1 deduplication and targeted recomputation."""

import csv
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from pymongo import ASCENDING, UpdateOne

from src.config import Settings
from src.deduplicator import resolve_duplicate
from src.incidents import ensure_utc
from src.metadata import load_cell_metadata
from src.metrics import bytes_to_gb, calculate_traffic_delta, compute_mean_prb, normalize_prb
from src.models import CleanReading
from src.reader import parse_kpi_row
from src.sleeping_cells import compute_valid_five_minute_traffic, detect_sleeping_cells
from src.stage3_processor import run_stage3_incidents
from src.stage4_processor import build_sleeping_detection_id, sleeping_config_from_settings
from src.storage import ensure_stage4_indexes, get_mongo_client, update_summary_stage4

logger = logging.getLogger(__name__)

EXPECTED_KPI_COLUMNS = [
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


@dataclass(frozen=True)
class LateRecoveryResult:
    """Summary returned after applying an authorised late-row CSV and downstream recomputation."""

    late_rows_read: int
    in_file_duplicates: int
    inserted_count: int
    replaced_count: int
    ignored_count: int
    affected_cells_count: int
    affected_sites_count: int
    clean_readings_count: int
    total_traffic_gb: float
    mean_prb: float
    counter_restarts: int
    planned_incidents_count: int
    unplanned_incidents_count: int
    sleeping_cell_ids: list[str]
    elapsed_seconds: float


def validate_kpi_csv_schema(
    late_csv_path: str | Path,
    reference_csv_path: str | Path | None = None,
) -> list[str]:
    """Validate that late_csv_path matches the expected KPI schema (and reference header if present)."""
    with open(late_csv_path, mode="r", newline="", encoding="utf-8") as handle:
        reader = csv.reader(handle)
        late_header = next(reader, None)

    if late_header is None:
        raise ValueError(f"Late KPI CSV is empty: {late_csv_path}")

    cleaned_header = [col.strip() for col in late_header]
    if cleaned_header != EXPECTED_KPI_COLUMNS:
        raise ValueError(
            f"Late KPI schema mismatch: expected {EXPECTED_KPI_COLUMNS}, got {cleaned_header}"
        )

    if reference_csv_path is not None and Path(reference_csv_path).exists():
        with open(reference_csv_path, mode="r", newline="", encoding="utf-8") as ref_handle:
            ref_header = next(csv.reader(ref_handle), None)
        cleaned_ref = [col.strip() for col in (ref_header or [])]
        if cleaned_header != cleaned_ref:
            raise ValueError(
                f"Late KPI header {cleaned_header} does not match reference {cleaned_ref}"
            )

    return cleaned_header


def read_deduplicated_late_readings(
    late_csv_path: str | Path,
    cell_lookup: dict,
) -> tuple[list[CleanReading], int, int]:
    """Stream late KPI rows, bypassing the ordinary R2 watermark while applying R1 within-file dedup."""
    by_key: dict[tuple[str, datetime], CleanReading] = {}
    total_rows = 0
    in_file_dups = 0

    with open(late_csv_path, mode="r", newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            total_rows += 1
            reading = parse_kpi_row(row, cell_lookup)
            key = (reading.cell_id, reading.ts)
            existing = by_key.get(key)
            if existing is not None:
                in_file_dups += 1
            by_key[key] = resolve_duplicate(existing, reading)

    deduped = sorted(by_key.values(), key=lambda r: (r.cell_id, r.ts))
    return deduped, total_rows, in_file_dups


def apply_late_readings_r1(
    readings_col,
    late_readings: list[CleanReading],
) -> tuple[int, int, int, set[str], set[str]]:
    """Apply R1 deduplication against existing MongoDB readings and upsert winners."""
    if not late_readings:
        return 0, 0, 0, set(), set()

    or_filters = [{"cell_id": r.cell_id, "ts": r.ts} for r in late_readings]
    existing_by_key: dict[tuple[str, datetime], tuple[object, int]] = {}
    for doc in readings_col.find(
        {"$or": or_filters},
        {"_id": 1, "cell_id": 1, "ts": 1, "ingest_seq": 1},
    ):
        key = (doc["cell_id"], ensure_utc(doc["ts"]))
        existing_by_key[key] = (doc["_id"], int(doc["ingest_seq"]))

    ops: list[UpdateOne] = []
    inserted = 0
    replaced = 0
    ignored = 0
    affected_cells: set[str] = set()
    affected_sites: set[str] = set()

    for reading in late_readings:
        key = (reading.cell_id, reading.ts)
        existing = existing_by_key.get(key)
        if existing is None:
            inserted += 1
            ops.append(
                UpdateOne(
                    {"cell_id": reading.cell_id, "ts": reading.ts},
                    {"$set": reading.to_mongo_doc()},
                    upsert=True,
                )
            )
            affected_cells.add(reading.cell_id)
            affected_sites.add(reading.site_id)
        else:
            existing_id, existing_seq = existing
            if reading.ingest_seq > existing_seq:
                replaced += 1
                ops.append(
                    UpdateOne(
                        {"_id": existing_id},
                        {"$set": reading.to_mongo_doc()},
                    )
                )
                affected_cells.add(reading.cell_id)
                affected_sites.add(reading.site_id)
            else:
                ignored += 1

    if ops:
        readings_col.bulk_write(ops, ordered=False)

    return inserted, replaced, ignored, affected_cells, affected_sites


def recompute_traffic_and_prb_targeted(
    db,
    affected_cells: set[str],
    bulk_batch_size: int = 2000,
) -> tuple[int, float, float, int]:
    """Recompute traffic_bytes & normalized_prb for affected cells and refresh global summary."""
    readings_col = db["readings"]

    if affected_cells:
        cursor = (
            readings_col.find(
                {"cell_id": {"$in": sorted(affected_cells)}},
                {
                    "_id": 1,
                    "cell_id": 1,
                    "ts": 1,
                    "dl_bytes_total": 1,
                    "prb_util_raw": 1,
                    "vendor": 1,
                },
            )
            .sort([("cell_id", ASCENDING), ("ts", ASCENDING)])
            .batch_size(bulk_batch_size)
        )

        prev_by_cell: dict[str, int] = {}
        ops: list[UpdateOne] = []
        for doc in cursor:
            cid = doc["cell_id"]
            counter = int(doc["dl_bytes_total"])
            prev_counter = prev_by_cell.get(cid)
            delta = calculate_traffic_delta(counter, prev_counter)
            prev_by_cell[cid] = counter
            norm_prb = normalize_prb(doc.get("prb_util_raw"), doc["vendor"])
            ops.append(
                UpdateOne(
                    {"_id": doc["_id"]},
                    {"$set": {"traffic_bytes": delta, "normalized_prb": norm_prb}},
                )
            )
            if len(ops) >= bulk_batch_size:
                readings_col.bulk_write(ops, ordered=False)
                ops.clear()
        if ops:
            readings_col.bulk_write(ops, ordered=False)

    agg = list(
        readings_col.aggregate(
            [
                {
                    "$group": {
                        "_id": None,
                        "readings_processed": {"$sum": 1},
                        "total_traffic_bytes": {"$sum": "$traffic_bytes"},
                        "prb_sum": {
                            "$sum": {
                                "$cond": [
                                    {"$ne": ["$normalized_prb", None]},
                                    "$normalized_prb",
                                    0.0,
                                ]
                            }
                        },
                        "prb_readings_included": {
                            "$sum": {
                                "$cond": [
                                    {"$ne": ["$normalized_prb", None]},
                                    1,
                                    0,
                                ]
                            }
                        },
                    }
                }
            ]
        )
    )
    row = agg[0] if agg else {}
    readings_processed = int(row.get("readings_processed", 0))
    total_traffic_bytes = int(row.get("total_traffic_bytes", 0))
    prb_sum = float(row.get("prb_sum", 0.0))
    prb_included = int(row.get("prb_readings_included", 0))

    # Count counter restarts accurately via sorted index projection.
    counter_restarts = 0
    prev_counter_by_cell: dict[str, int] = {}
    for doc in (
        readings_col.find({}, {"_id": 0, "cell_id": 1, "dl_bytes_total": 1})
        .sort([("cell_id", ASCENDING), ("ts", ASCENDING)])
        .batch_size(8000)
    ):
        cid = doc["cell_id"]
        counter = int(doc["dl_bytes_total"])
        prev = prev_counter_by_cell.get(cid)
        if prev is not None and counter < prev:
            counter_restarts += 1
        prev_counter_by_cell[cid] = counter

    total_traffic_gb = bytes_to_gb(total_traffic_bytes, precision=2)
    mean_prb = compute_mean_prb(prb_sum, prb_included, precision=2)

    db["analytics_summary"].update_one(
        {"_id": "kpi_summary"},
        {
            "$set": {
                "total_traffic_bytes": total_traffic_bytes,
                "total_traffic_gb": total_traffic_gb,
                "mean_prb": mean_prb,
                "readings_processed": readings_processed,
                "prb_readings_included": prb_included,
                "counter_restarts": counter_restarts,
                "updated_at": datetime.now(timezone.utc),
            }
        },
        upsert=True,
    )

    return readings_processed, total_traffic_gb, mean_prb, counter_restarts


def recompute_sleeping_cells_targeted(
    db,
    settings: Settings,
    cell_metadata: dict,
    affected_sites: set[str],
    day2_start: datetime | None = None,
) -> list[str]:
    """Recompute sleeping cells and near-miss counts for affected sites and sync MongoDB."""
    ensure_stage4_indexes(db)
    sleeping_col = db["sleeping_cells"]
    updated_near_miss_count: int | None = None

    if affected_sites:
        if day2_start is None:
            minmax = list(
                db["readings"].aggregate([{"$group": {"_id": None, "min_ts": {"$min": "$ts"}}}])
            )
            if minmax and minmax[0].get("min_ts") is not None:
                first_day = ensure_utc(minmax[0]["min_ts"]).replace(
                    hour=0, minute=0, second=0, microsecond=0
                )
                day2_start = first_day + timedelta(days=1)

        config = sleeping_config_from_settings(settings)
        projection = {
            "_id": 0,
            "cell_id": 1,
            "site_id": 1,
            "ts": 1,
            "dl_bytes_total": 1,
            "avail_sec": 1,
            "rrc_conn": 1,
            "call_attempts": 1,
        }
        affected_meta = {
            cid: meta
            for cid, meta in cell_metadata.items()
            if meta.site_id in affected_sites
        }
        cursor = (
            db["readings"]
            .find({"site_id": {"$in": sorted(affected_sites)}}, projection)
            .sort([("cell_id", ASCENDING), ("ts", ASCENDING)])
            .batch_size(4000)
        )
        traffic_by_cell = compute_valid_five_minute_traffic(
            cursor,
            slot_minutes=config.slot_minutes,
        )
        candidates = detect_sleeping_cells(
            traffic_by_cell=traffic_by_cell,
            cell_metadata=affected_meta,
            config=config,
            day2_start=day2_start,
        )
        confirmed = [c for c in candidates if c.classification == "confirmed"]
        affected_near_misses = [c for c in candidates if c.classification == "near_miss"]

        # Calculate unaffected-site near-miss contribution safely from existing MongoDB readings.
        unaffected_meta = {
            cid: meta
            for cid, meta in cell_metadata.items()
            if meta.site_id not in affected_sites
        }
        unaffected_near_miss_count = 0
        if unaffected_meta:
            unaffected_cursor = (
                db["readings"]
                .find({"site_id": {"$nin": sorted(affected_sites)}}, projection)
                .sort([("cell_id", ASCENDING), ("ts", ASCENDING)])
                .batch_size(4000)
            )
            unaffected_traffic = compute_valid_five_minute_traffic(
                unaffected_cursor,
                slot_minutes=config.slot_minutes,
            )
            unaffected_candidates = detect_sleeping_cells(
                traffic_by_cell=unaffected_traffic,
                cell_metadata=unaffected_meta,
                config=config,
                day2_start=day2_start,
            )
            unaffected_near_miss_count = sum(
                1 for c in unaffected_candidates if c.classification == "near_miss"
            )
        updated_near_miss_count = len(affected_near_misses) + unaffected_near_miss_count

        now_utc = datetime.now(timezone.utc)
        thresholds_dict = {
            "slot_minutes": config.slot_minutes,
            "traffic_ratio_threshold": config.traffic_ratio_threshold,
            "min_day1_busy_traffic_bytes": config.min_day1_busy_traffic_bytes,
            "min_consecutive_slots": config.min_consecutive_slots,
            "min_near_miss_slots": config.min_near_miss_slots,
            "peer_min_avg_traffic_bytes": config.peer_min_avg_traffic_bytes,
            "min_active_peers": config.min_active_peers,
            "min_active_peer_ratio": config.min_active_peer_ratio,
        }
        new_ids: list[str] = []
        if confirmed:
            ops: list[UpdateOne] = []
            for c in confirmed:
                det_id = build_sleeping_detection_id(c.cell_id, c.start, c.end)
                new_ids.append(det_id)
                doc = {
                    "_id": det_id,
                    "cell_id": c.cell_id,
                    "site_id": c.site_id,
                    "start": c.start,
                    "end": c.end,
                    "duration_minutes": c.duration_minutes,
                    "consecutive_slots": c.consecutive_slots,
                    "day1_traffic_bytes": c.day1_traffic_bytes,
                    "day2_traffic_bytes": c.day2_traffic_bytes,
                    "day1_average_traffic_bytes": c.day1_average_traffic_bytes,
                    "day2_average_traffic_bytes": c.day2_average_traffic_bytes,
                    "traffic_ratio": c.traffic_ratio,
                    "rrc_conn_evidence": c.rrc_conn_evidence,
                    "call_attempts_evidence": c.call_attempts_evidence,
                    "peer_evidence": c.peer_evidence,
                    "is_decommissioned": c.is_decommissioned,
                    "reason": c.reason,
                    "thresholds": thresholds_dict,
                }
                ops.append(
                    UpdateOne(
                        {"_id": det_id},
                        {"$set": {**doc, "updated_at": now_utc}, "$setOnInsert": {"created_at": now_utc}},
                        upsert=True,
                    )
                )
            sleeping_col.bulk_write(ops, ordered=False)

        stale_filter: dict = {"site_id": {"$in": sorted(affected_sites)}}
        if new_ids:
            stale_filter["_id"] = {"$nin": new_ids}
        sleeping_col.delete_many(stale_filter)

    stored_windows = list(sleeping_col.find({}, {"_id": 1, "cell_id": 1}))
    confirmed_cell_ids = sorted({doc["cell_id"] for doc in stored_windows})
    summary_updates: dict = {
        "sleeping_cells_count": len(confirmed_cell_ids),
        "sleeping_cell_ids": confirmed_cell_ids,
        "sleeping_cells_csv": ",".join(confirmed_cell_ids),
        "sleeping_windows_count": len(stored_windows),
        "stage4_updated_at": datetime.now(timezone.utc),
    }
    if updated_near_miss_count is not None:
        summary_updates["near_miss_windows_count"] = updated_near_miss_count

    update_summary_stage4(db, summary_updates)
    return confirmed_cell_ids


def recover_late_kpi_file(
    settings: Settings,
    late_csv_path: str | Path | None = None,
    reference_csv_path: str | Path | None = None,
    day2_start: datetime | None = None,
) -> LateRecoveryResult:
    """Apply authorised late-row CSV (A6) and recompute affected downstream metrics + A7 incidents."""
    start_time = time.perf_counter()
    late_path = Path(late_csv_path or settings.late_kpi_csv_path)
    ref_path = reference_csv_path if reference_csv_path is not None else settings.kpi_csv_path

    validate_kpi_csv_schema(late_path, ref_path)
    cell_lookup = load_cell_metadata(settings.cells_csv_path)
    late_readings, total_rows, in_file_dups = read_deduplicated_late_readings(
        late_path, cell_lookup
    )

    client = get_mongo_client(settings.mongo_uri)
    try:
        db = client[settings.mongo_db_name]
        inserted, replaced, ignored, affected_cells, affected_sites = apply_late_readings_r1(
            db["readings"], late_readings
        )
        readings_processed, total_traffic_gb, mean_prb, counter_restarts = (
            recompute_traffic_and_prb_targeted(db, affected_cells)
        )
        sleeping_cell_ids = recompute_sleeping_cells_targeted(
            db, settings, cell_lookup, affected_sites, day2_start=day2_start
        )
    finally:
        client.close()

    # A7: Recompute all incidents from updated MongoDB readings using the 3-consecutive-slot rule.
    stage3_res = run_stage3_incidents(settings)
    elapsed = time.perf_counter() - start_time

    logger.info(
        "Late recovery finished: read=%d inserted=%d replaced=%d ignored=%d "
        "clean_total=%d traffic_gb=%.2f mean_prb=%.2f unplanned=%d planned=%d elapsed=%.2fs",
        total_rows,
        inserted,
        replaced,
        ignored,
        readings_processed,
        total_traffic_gb,
        mean_prb,
        stage3_res.unplanned_incidents_count,
        stage3_res.planned_incidents_count,
        elapsed,
    )

    return LateRecoveryResult(
        late_rows_read=total_rows,
        in_file_duplicates=in_file_dups,
        inserted_count=inserted,
        replaced_count=replaced,
        ignored_count=ignored,
        affected_cells_count=len(affected_cells),
        affected_sites_count=len(affected_sites),
        clean_readings_count=readings_processed,
        total_traffic_gb=total_traffic_gb,
        mean_prb=mean_prb,
        counter_restarts=counter_restarts,
        planned_incidents_count=stage3_res.planned_incidents_count,
        unplanned_incidents_count=stage3_res.unplanned_incidents_count,
        sleeping_cell_ids=sleeping_cell_ids,
        elapsed_seconds=elapsed,
    )
