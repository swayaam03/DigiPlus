"""CLI entry point for running Stage 3 incident detection and maintenance classification."""

import argparse
import logging
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config import get_settings
from src.stage3_processor import run_stage3_incidents


def parse_args() -> argparse.Namespace:
    """Parse CLI overrides for Stage 3 execution."""
    parser = argparse.ArgumentParser(
        description="Run Stage 3 incident detection and maintenance classification."
    )
    parser.add_argument("--cells-csv", type=str, default=None, help="Path to cells metadata CSV.")
    parser.add_argument("--maintenance-csv", type=str, default=None, help="Path to maintenance CSV.")
    parser.add_argument("--db-name", type=str, default=None, help="Target MongoDB database name.")
    parser.add_argument("--mongo-uri", type=str, default=None, help="MongoDB connection URI.")
    return parser.parse_args()


def main() -> None:
    """Load settings, run Stage 3, and print incident summary."""
    args = parse_args()
    settings = get_settings()

    updates: dict = {}
    if args.cells_csv is not None:
        updates["cells_csv_path"] = args.cells_csv
    if args.maintenance_csv is not None:
        updates["maintenance_csv_path"] = args.maintenance_csv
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

    result = run_stage3_incidents(settings)
    print("\n=== Stage 3 Summary ===")
    print(f"Cell-level incidents:       {result.cell_incidents_count}")
    print(f"Merged site incidents:      {result.site_incidents_count}")
    print(f"Planned incidents:          {result.planned_incidents_count}")
    print(f"Unplanned incidents (A3):   {result.unplanned_incidents_count}")
    print(f"Decommissioned cells:       {result.decommissioned_cells_count}")
    print(f"Stale incidents removed:    {result.stale_removed_count}")
    print(f"Elapsed seconds:            {result.elapsed_seconds:.2f}s")


if __name__ == "__main__":
    main()
