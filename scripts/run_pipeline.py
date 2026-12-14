"""CLI entry point for running the Stage 1 KPI cleaning pipeline."""

import argparse
import logging
import sys
from pathlib import Path

# Ensure project root is on sys.path when invoked as `python scripts/run_pipeline.py`
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config import get_settings
from src.pipeline import run_stage1_pipeline


def parse_args() -> argparse.Namespace:
    """Parse CLI overrides for pipeline execution."""
    parser = argparse.ArgumentParser(
        description="Run Stage 1 Mobile Network KPI ingestion and cleaning pipeline."
    )
    parser.add_argument("--workers", type=int, default=None, help="Number of worker processes.")
    parser.add_argument("--batch-size", type=int, default=None, help="Rows per worker batch.")
    parser.add_argument("--queue-maxsize", type=int, default=None, help="Bounded queue size.")
    parser.add_argument("--kpi-csv", type=str, default=None, help="Path to KPI 5-min CSV.")
    parser.add_argument("--cells-csv", type=str, default=None, help="Path to cells metadata CSV.")
    parser.add_argument("--db-name", type=str, default=None, help="Target MongoDB database name.")
    parser.add_argument("--mongo-uri", type=str, default=None, help="MongoDB connection URI.")
    parser.add_argument(
        "--drop-existing",
        action="store_true",
        help="Drop the readings collection before running (for clean benchmark runs).",
    )
    return parser.parse_args()


def main() -> None:
    """Load settings, apply CLI overrides, run Stage 1, and print summary."""
    args = parse_args()
    settings = get_settings()

    updates: dict = {}
    if args.workers is not None:
        updates["workers"] = args.workers
    if args.batch_size is not None:
        updates["batch_size"] = args.batch_size
    if args.queue_maxsize is not None:
        updates["queue_maxsize"] = args.queue_maxsize
    if args.kpi_csv is not None:
        updates["kpi_csv_path"] = args.kpi_csv
    if args.cells_csv is not None:
        updates["cells_csv_path"] = args.cells_csv
    if args.db_name is not None:
        updates["mongo_db_name"] = args.db_name
    if args.mongo_uri is not None:
        updates["mongo_uri"] = args.mongo_uri

    if updates:
        settings = settings.model_copy(update=updates)

    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    result = run_stage1_pipeline(settings, drop_readings=args.drop_existing)
    print("\n=== Stage 1 Summary ===")
    print(f"Workers:             {result.workers}")
    print(f"Raw rows read:       {result.raw_rows_read}")
    print(f"Duplicates resolved: {result.duplicates_resolved}")
    print(f"Clean rows written:  {result.clean_rows_written}")
    print(f"MongoDB clean count: {result.db_clean_count}")
    print(f"Late after finalize: {result.late_after_finalize}")
    print(f"Elapsed seconds:     {result.elapsed_seconds:.2f}s")
    print(f"Throughput:          {result.rows_per_second:.1f} rows/s")


if __name__ == "__main__":
    main()
