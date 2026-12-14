"""Multiprocessing worker that buffers slots, resolves duplicates, and persists to MongoDB."""

import logging
from multiprocessing import Queue
import time

from src.deduplicator import SlotBuffer
from src.models import CleanReading
from src.storage import bulk_upsert_readings, get_mongo_client


def worker_process(
    worker_id: int,
    input_queue: Queue,
    stats_queue: Queue,
    mongo_uri: str,
    mongo_db_name: str,
    watermark_seconds: int,
    log_level: str,
) -> None:
    """Consume reading batches from a bounded queue, finalize slots, and upsert into MongoDB."""
    logging.basicConfig(
        level=getattr(logging, log_level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    logger = logging.getLogger(f"worker.{worker_id}")
    logger.info("Worker %d started", worker_id)

    client = get_mongo_client(mongo_uri)
    readings_col = client[mongo_db_name]["readings"]
    slot_buffer = SlotBuffer(watermark_seconds=watermark_seconds)

    worker_start = time.perf_counter()
    raw_received = 0
    batches_processed = 0
    finalized_written = 0

    try:
        while True:
            batch: list[CleanReading] | None = input_queue.get()
            if batch is None:
                remaining = slot_buffer.pop_finalized(flush_all=True)
                finalized_written += bulk_upsert_readings(readings_col, remaining)
                logger.info(
                    "Worker %d EOF flush complete: flushed=%d total_written=%d",
                    worker_id,
                    len(remaining),
                    finalized_written,
                )
                break

            batches_processed += 1
            raw_received += len(batch)
            for reading in batch:
                slot_buffer.add(reading)

            ready = slot_buffer.pop_finalized(flush_all=False)
            if ready:
                finalized_written += bulk_upsert_readings(readings_col, ready)
    finally:
        client.close()

    duration_seconds = round(time.perf_counter() - worker_start, 4)
    throughput = round(raw_received / duration_seconds, 1) if duration_seconds > 0 else 0.0

    stats_queue.put(
        {
            "worker_id": worker_id,
            "raw_received": raw_received,
            "batches_processed": batches_processed,
            "duplicates_resolved": slot_buffer.duplicates_resolved,
            "finalized_written": finalized_written,
            "late_after_finalize": slot_buffer.late_after_finalize,
            "duration_seconds": duration_seconds,
            "throughput_rows_per_sec": throughput,
            "status": "Completed",
            "errors": None,
        }
    )
