"""CLI entry point for Change Request A6/A7: authorised late-row recovery & 3-slot incident recomputation."""

import argparse
import logging
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config import get_settings
from src.late_recovery import recover_late_kpi_file


def parse_args() -> argparse.Namespace:
    """Parse CLI options for late-row recovery."""
    parser = argparse.ArgumentParser(
        description="Apply authorised late KPI CSV (A6) and recompute A7 3-slot incidents."
    )
    parser.add_argument("--late-csv", type=str, default=None, help="Path to late KPI CSV file.")
    parser.add_argument("--db-name", type=str, default=None, help="Target MongoDB database name.")
    parser.add_argument("--mongo-uri", type=str, default=None, help="MongoDB connection URI.")
    return parser.parse_args()


def main() -> None:
    """Execute authorised late recovery and print updated A1-A7 summary."""
    args = parse_args()
    settings = get_settings()

    updates: dict = {}
    if args.late_csv is not None:
        updates["late_kpi_csv_path"] = args.late_csv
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

    res = recover_late_kpi_file(settings)
    print("\n=== Change Request A6 & A7 Recovery Summary ===")
    print(f"Late rows read:              {res.late_rows_read}")
    print(f"In-file duplicates:          {res.in_file_duplicates}")
    print(f"Inserted (missing slots):    {res.inserted_count}")
    print(f"Replaced (higher seq):       {res.replaced_count}")
    print(f"Ignored (stored seq higher): {res.ignored_count}")
    print(f"Affected cells / sites:      {res.affected_cells_count} / {res.affected_sites_count}")
    print(f"A6 Clean reading count:      {res.clean_readings_count}")
    print(f"A2 Total traffic (GB):       {res.total_traffic_gb:.2f}")
    print(f"A4 Mean PRB (%):             {res.mean_prb:.2f}")
    print(f"Counter restarts:            {res.counter_restarts}")
    print(f"Planned incidents:           {res.planned_incidents_count}")
    print(f"A7 Unplanned incidents:      {res.unplanned_incidents_count}")
    print(f"A5 Sleeping cells:           {','.join(res.sleeping_cell_ids)}")
    print(f"Elapsed seconds:             {res.elapsed_seconds:.2f}s")


if __name__ == "__main__":
    main()
