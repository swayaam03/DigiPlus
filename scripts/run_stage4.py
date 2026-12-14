"""CLI entry point for running Stage 4 sleeping-cell detection."""

import argparse
import logging
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config import get_settings
from src.stage4_processor import run_stage4_sleeping_cells


def parse_args() -> argparse.Namespace:
    """Parse CLI overrides for Stage 4 sleeping-cell detection."""
    parser = argparse.ArgumentParser(
        description="Run Stage 4 sleeping-cell detection and print candidates & near misses."
    )
    parser.add_argument("--cells-csv", type=str, default=None, help="Path to cells metadata CSV.")
    parser.add_argument("--db-name", type=str, default=None, help="Target MongoDB database name.")
    parser.add_argument("--mongo-uri", type=str, default=None, help="MongoDB connection URI.")
    parser.add_argument("--ratio-threshold", type=float, default=None, help="Max Day2/Day1 ratio (default 0.05).")
    parser.add_argument("--min-day1-busy", type=int, default=None, help="Min Day 1 traffic bytes per slot.")
    parser.add_argument("--min-slots", type=int, default=None, help="Min consecutive qualifying slots.")
    parser.add_argument("--peer-min-avg", type=int, default=None, help="Min peer avg traffic bytes per slot.")
    return parser.parse_args()


def main() -> None:
    """Load settings, run Stage 4, and print summary."""
    args = parse_args()
    settings = get_settings()

    updates: dict = {}
    if args.cells_csv is not None:
        updates["cells_csv_path"] = args.cells_csv
    if args.db_name is not None:
        updates["mongo_db_name"] = args.db_name
    if args.mongo_uri is not None:
        updates["mongo_uri"] = args.mongo_uri
    if args.ratio_threshold is not None:
        updates["sleeping_traffic_ratio_threshold"] = args.ratio_threshold
    if args.min_day1_busy is not None:
        updates["sleeping_min_day1_busy_traffic_bytes"] = args.min_day1_busy
    if args.min_slots is not None:
        updates["sleeping_min_consecutive_slots"] = args.min_slots
    if args.peer_min_avg is not None:
        updates["sleeping_peer_min_avg_traffic_bytes"] = args.peer_min_avg
    if updates:
        settings = settings.model_copy(update=updates)

    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    result = run_stage4_sleeping_cells(settings, print_report=True)
    print("\n=== Stage 4 Summary ===")
    print(f"Confirmed sleeping windows: {len(result.confirmed_windows)}")
    print(f"Confirmed sleeping cells:   {len(result.confirmed_cell_ids)}")
    print(f"A5 Sleeping cell IDs:       {','.join(result.confirmed_cell_ids)}")
    print(f"Near-miss windows:          {len(result.near_miss_windows)}")
    print(f"Stale detections removed:   {result.stale_removed_count}")
    print(f"Elapsed seconds:            {result.elapsed_seconds:.2f}s")


if __name__ == "__main__":
    main()
