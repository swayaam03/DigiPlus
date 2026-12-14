"""Stage 1 pipeline orchestrator: streaming CSV reader -> site router -> bounded worker queues."""

from dataclasses import dataclass
from datetime import datetime, timezone
import logging
import multiprocessing as mp
import queue
import time

from src.config import Settings
from src.metadata import load_cell_metadata
from src.models import CleanReading
from src.reader import stream_kpi_readings
from src.router import route_site_to_worker
from src.storage import ensure_stage1_indexes, get_mongo_client, save_worker_run_stats
from src.worker import worker_process

logger = logging.getLogger(__name__)


def _put_or_abort_on_worker_failure(
    target_queue: mp.Queue,
    item: list[CleanReading] | None,
    proc: mp.Process,
) -> None:
    """Put item into a bounded worker queue without deadlocking if the worker crashes."""
    while True:
        try:
            target_queue.put(item, timeout=0.5)
            return
        except queue.Full:
            if not proc.is_alive():
                raise RuntimeError(
                    f"Worker {proc.name} terminated unexpectedly with exit code {proc.exitcode}"
                ) from None


@dataclass(frozen=True)
class PipelineResult:
    """Execution summary returned after a Stage 1 pipeline run."""

    workers: int
    raw_rows_read: int
    duplicates_resolved: int
    clean_rows_written: int
    db_clean_count: int
    late_after_finalize: int
    elapsed_seconds: float
    rows_per_second: float


def run_stage1_pipeline(
    settings: Settings,
    drop_readings: bool = False,
) -> PipelineResult:
    """Stream kpi_5min.csv, route by site_id, deduplicate slots, and persist clean readings."""
    start_time = time.perf_counter()

    cell_lookup = load_cell_metadata(settings.cells_csv_path)
    logger.info("Loaded metadata for %d cells", len(cell_lookup))

    coord_client = get_mongo_client(settings.mongo_uri)
    try:
        db = coord_client[settings.mongo_db_name]
        if drop_readings:
            db["readings"].drop()
            logger.info("Dropped existing 'readings' collection")
        ensure_stage1_indexes(db)
    finally:
        coord_client.close()

    ctx = mp.get_context("spawn")
    queues = [
        ctx.Queue(maxsize=settings.queue_maxsize) for _ in range(settings.workers)
    ]
    stats_queue = ctx.Queue()

    processes = [
        ctx.Process(
            target=worker_process,
            args=(
                worker_id,
                queues[worker_id],
                stats_queue,
                settings.mongo_uri,
                settings.mongo_db_name,
                settings.watermark_seconds,
                settings.log_level,
            ),
            name=f"kpi-worker-{worker_id}",
        )
        for worker_id in range(settings.workers)
    ]

    for proc in processes:
        proc.start()

    worker_batches: list[list[CleanReading]] = [[] for _ in range(settings.workers)]
    raw_rows_read = 0

    try:
        for reading in stream_kpi_readings(settings.kpi_csv_path, cell_lookup):
            raw_rows_read += 1
            worker_id = route_site_to_worker(reading.site_id, settings.workers)
            batch = worker_batches[worker_id]
            batch.append(reading)
            if len(batch) >= settings.batch_size:
                _put_or_abort_on_worker_failure(
                    queues[worker_id], batch, processes[worker_id]
                )
                worker_batches[worker_id] = []

        # Flush remaining partial batches and signal EOF to each worker.
        for worker_id, batch in enumerate(worker_batches):
            if batch:
                _put_or_abort_on_worker_failure(
                    queues[worker_id], batch, processes[worker_id]
                )
            _put_or_abort_on_worker_failure(
                queues[worker_id], None, processes[worker_id]
            )

        # Join workers BEFORE draining stats_queue so a crashed worker cannot hang get().
        for proc in processes:
            proc.join()
            if proc.exitcode != 0:
                raise RuntimeError(
                    f"Worker {proc.name} exited with non-zero code {proc.exitcode}"
                )

        worker_stats = [stats_queue.get(timeout=5.0) for _ in range(settings.workers)]
    except Exception:
        for q in queues:
            q.cancel_join_thread()
        stats_queue.cancel_join_thread()
        for proc in processes:
            if proc.is_alive():
                proc.terminate()
            proc.join(timeout=2.0)
        raise
    finally:
        for q in queues:
            q.close()
        stats_queue.close()

    duplicates_resolved = sum(s["duplicates_resolved"] for s in worker_stats)
    clean_rows_written = sum(s["finalized_written"] for s in worker_stats)
    late_after_finalize = sum(s["late_after_finalize"] for s in worker_stats)

    verify_client = get_mongo_client(settings.mongo_uri)
    elapsed = time.perf_counter() - start_time
    rps = raw_rows_read / elapsed if elapsed > 0 else 0.0
    try:
        verify_db = verify_client[settings.mongo_db_name]
        db_clean_count = verify_db["readings"].count_documents({})
        save_worker_run_stats(
            verify_db,
            {
                "_id": "latest_run",
                "workers_count": settings.workers,
                "recorded_at_utc": datetime.now(timezone.utc),
                "total_duration_seconds": round(elapsed, 4),
                "raw_rows_read": raw_rows_read,
                "workers": sorted(worker_stats, key=lambda w: w["worker_id"]),
            },
        )
    finally:
        verify_client.close()

    logger.info(
        "Stage 1 finished: workers=%d raw_rows=%d duplicates_resolved=%d "
        "clean_written=%d db_count=%d elapsed=%.2fs throughput=%.1f rows/s",
        settings.workers,
        raw_rows_read,
        duplicates_resolved,
        clean_rows_written,
        db_clean_count,
        elapsed,
        rps,
    )

    return PipelineResult(
        workers=settings.workers,
        raw_rows_read=raw_rows_read,
        duplicates_resolved=duplicates_resolved,
        clean_rows_written=clean_rows_written,
        db_clean_count=db_clean_count,
        late_after_finalize=late_after_finalize,
        elapsed_seconds=elapsed,
        rows_per_second=rps,
    )
