"""Cell metadata loader for cells.csv."""

import csv
from pathlib import Path

from src.models import CellMetadata, parse_utc_timestamp


def load_cell_metadata(cells_csv_path: str | Path) -> dict[str, CellMetadata]:
    """Load cell metadata into a dictionary keyed by cell_id."""
    cells: dict[str, CellMetadata] = {}
    with open(cells_csv_path, mode="r", newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            decomm_raw = (row.get("decommissioned_at") or "").strip()
            decomm_dt = parse_utc_timestamp(decomm_raw) if decomm_raw else None
            cell = CellMetadata(
                cell_id=row["cell_id"].strip(),
                site_id=row["site_id"].strip(),
                cluster=row["cluster"].strip(),
                vendor=row["vendor"].strip(),
                band_mhz=int(row["band_mhz"]),
                status=row["status"].strip(),
                decommissioned_at=decomm_dt,
            )
            cells[cell.cell_id] = cell
    return cells
