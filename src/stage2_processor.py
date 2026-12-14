"""Stage 2 processor: streaming traffic delta & PRB normalization over MongoDB readings."""

from dataclasses import dataclass
from datetime import datetime, timezone
import logging
import time

from pymongo import ASCENDING, UpdateOne

from src.config import Settings
from src.metrics import (
    bytes_to_gb,
    calculate_traffic_delta,
    compute_mean_prb,
    normalize_prb,
)
from src.storage import get_mongo_client, save_analytics_summary

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Stage2Result:
    """Summary metrics returned after running Stage 2."""

    readings_processed: int
    prb_readings_included: int
    counter_restarts: int
    total_traffic_bytes: int
    total_traffic_gb: float
    mean_prb: float
    elapsed_seconds: float


def run_stage2_analytics(
    settings: Settings,
    bulk_batch_size: int = 2000,
) -> Stage2Result:
    """Stream clean readings per cell in chronological order, compute traffic & PRB, and persist."""
    start_time = time.perf_counter()

    client = get_mongo_client(settings.mongo_uri)
    try:
        db = client[settings.mongo_db_name]
        readings_col = db["readings"]

        # Sort aligns with Stage 1 unique index (cell_id, ts), avoiding in-memory DB sort.
        cursor = (
            readings_col.find(
                {},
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

        previous_counter_by_cell: dict[str, int] = {}
        bulk_ops: list[UpdateOne] = []

        readings_processed = 0
        prb_readings_included = 0
        counter_restarts = 0
        total_traffic_bytes = 0
        prb_sum = 0.0

        for doc in cursor:
            cell_id = doc["cell_id"]
            current_counter = int(doc["dl_bytes_total"])
            prev_counter = previous_counter_by_cell.get(cell_id)

            traffic_bytes = calculate_traffic_delta(current_counter, prev_counter)
            if prev_counter is not None and current_counter < prev_counter:
                counter_restarts += 1
            previous_counter_by_cell[cell_id] = current_counter

            normalized_prb = normalize_prb(doc.get("prb_util_raw"), doc["vendor"])

            readings_processed += 1
            total_traffic_bytes += traffic_bytes
            if normalized_prb is not None:
                prb_sum += normalized_prb
                prb_readings_included += 1

            bulk_ops.append(
                UpdateOne(
                    {"_id": doc["_id"]},
                    {
                        "$set": {
                            "traffic_bytes": traffic_bytes,
                            "normalized_prb": normalized_prb,
                        }
                    },
                )
            )

            if len(bulk_ops) >= bulk_batch_size:
                readings_col.bulk_write(bulk_ops, ordered=False)
                bulk_ops.clear()

        if bulk_ops:
            readings_col.bulk_write(bulk_ops, ordered=False)
            bulk_ops.clear()

        total_traffic_gb = bytes_to_gb(total_traffic_bytes, precision=2)
        mean_prb = compute_mean_prb(prb_sum, prb_readings_included, precision=2)
        elapsed = time.perf_counter() - start_time

        summary_doc = {
            "_id": "kpi_summary",
            "total_traffic_bytes": total_traffic_bytes,
            "total_traffic_gb": total_traffic_gb,
            "mean_prb": mean_prb,
            "readings_processed": readings_processed,
            "prb_readings_included": prb_readings_included,
            "counter_restarts": counter_restarts,
            "updated_at": datetime.now(timezone.utc),
        }
        save_analytics_summary(db, summary_doc)

        logger.info(
            "Stage 2 finished: readings=%d valid_prb=%d restarts=%d "
            "traffic_gb=%.2f mean_prb=%.2f elapsed=%.2fs",
            readings_processed,
            prb_readings_included,
            counter_restarts,
            total_traffic_gb,
            mean_prb,
            elapsed,
        )

        return Stage2Result(
            readings_processed=readings_processed,
            prb_readings_included=prb_readings_included,
            counter_restarts=counter_restarts,
            total_traffic_bytes=total_traffic_bytes,
            total_traffic_gb=total_traffic_gb,
            mean_prb=mean_prb,
            elapsed_seconds=elapsed,
        )
    finally:
        client.close()
