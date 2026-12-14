"""Run Stages 1 through 4 end-to-end in order using existing stage processors."""

import argparse
import logging
import sys
import time

from src.config import get_settings
from src.pipeline import run_stage1_pipeline
from src.stage2_processor import run_stage2_analytics
from src.stage3_processor import run_stage3_incidents
from src.stage4_processor import run_stage4_sleeping_cells


def parse_args() -> argparse.Namespace:
    """Parse CLI options for end-to-end Stages 1-4 execution."""
    parser = argparse.ArgumentParser(
        description="Execute Mobile Network KPI Pipeline Stages 1 through 4 sequentially."
    )
    parser.add_argument("--workers", type=int, default=None, help="Stage 1 worker count.")
    parser.add_argument(
        "--drop-existing",
        action="store_true",
        help="Drop readings collection before Stage 1 (default runs idempotently).",
    )
    parser.add_argument(
        "--quiet-stage4",
        action="store_true",
        help="Suppress detailed Stage 4 candidate/near-miss console report.",
    )
    return parser.parse_args()


def main() -> int:
    """Execute Stages 1-4 sequentially, stop on first failure, and report timings."""
    args = parse_args()
    settings = get_settings()
    if args.workers is not None:
        settings = settings.model_copy(update={"workers": args.workers})

    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    logger = logging.getLogger("run_all")

    total_start = time.perf_counter()

    try:
        logger.info("Starting Stage 1: CSV ingestion & cleaning...")
        s1 = run_stage1_pipeline(settings, drop_readings=args.drop_existing)

        logger.info("Starting Stage 2: Traffic calculation & PRB normalization...")
        s2 = run_stage2_analytics(settings)

        logger.info("Starting Stage 3: Incident detection & maintenance classification...")
        s3 = run_stage3_incidents(settings)

        logger.info("Starting Stage 4: Sleeping-cell detection...")
        s4 = run_stage4_sleeping_cells(settings, print_report=not args.quiet_stage4)
    except Exception as exc:
        logger.exception("Pipeline aborted due to stage failure: %s", exc)
        return 1

    total_elapsed = time.perf_counter() - total_start

    print("\n=== Stages 1-4 End-to-End Summary ===")
    print(f"Stage 1 duration: {s1.elapsed_seconds:.2f}s | Clean readings (A1): {s1.db_clean_count}")
    print(f"Stage 2 duration: {s2.elapsed_seconds:.2f}s | Traffic (A2): {s2.total_traffic_gb:.2f} GB | Mean PRB (A4): {s2.mean_prb:.2f}%")
    print(f"Stage 3 duration: {s3.elapsed_seconds:.2f}s | Unplanned incidents (A3): {s3.unplanned_incidents_count} (Planned: {s3.planned_incidents_count})")
    print(f"Stage 4 duration: {s4.elapsed_seconds:.2f}s | Sleeping cells (A5): {','.join(s4.confirmed_cell_ids)} (Near misses: {len(s4.near_miss_windows)})")
    print(f"Total end-to-end time: {total_elapsed:.2f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
