"""CLI entry point for running Stage 2 traffic calculation and PRB analytics."""

import argparse
import logging
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config import get_settings
from src.stage2_processor import run_stage2_analytics


def parse_args() -> argparse.Namespace:
    """Parse CLI overrides for Stage 2 analytics."""
    parser = argparse.ArgumentParser(
        description="Run Stage 2 traffic calculation and PRB normalization."
    )
    parser.add_argument("--batch-size", type=int, default=2000, help="MongoDB cursor/bulk batch size.")
    parser.add_argument("--db-name", type=str, default=None, help="Target MongoDB database name.")
    parser.add_argument("--mongo-uri", type=str, default=None, help="MongoDB connection URI.")
    return parser.parse_args()


def main() -> None:
    """Load settings, run Stage 2, and print calculated summary."""
    args = parse_args()
    settings = get_settings()

    updates: dict = {}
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

    result = run_stage2_analytics(settings, bulk_batch_size=args.batch_size)
    print("\n=== Stage 2 Summary ===")
    print(f"Readings processed:    {result.readings_processed}")
    print(f"Valid PRB readings:    {result.prb_readings_included}")
    print(f"Counter restarts:      {result.counter_restarts}")
    print(f"Total traffic (bytes): {result.total_traffic_bytes}")
    print(f"Total traffic (GB):    {result.total_traffic_gb:.2f}")
    print(f"Mean PRB (%):          {result.mean_prb:.2f}")
    print(f"Elapsed seconds:       {result.elapsed_seconds:.2f}s")


if __name__ == "__main__":
    main()
