"""Streaming CSV reader for 5-minute KPI records (no pandas, constant memory)."""

import csv
from collections.abc import Iterator
from pathlib import Path

from src.models import (
    CellMetadata,
    CleanReading,
    parse_optional_float,
    parse_utc_timestamp,
)


def parse_kpi_row(
    row: dict[str, str],
    cell_lookup: dict[str, CellMetadata],
) -> CleanReading:
    """Parse one raw CSV dict row and enrich it with cell/site metadata."""
    cell_id = row["cell_id"].strip()
    cell = cell_lookup.get(cell_id)
    if cell is None:
        raise ValueError(f"Unknown cell_id encountered in KPI CSV: {cell_id!r}")

    return CleanReading(
        ingest_seq=int(row["ingest_seq"]),
        ts=parse_utc_timestamp(row["ts"]),
        cell_id=cell_id,
        site_id=cell.site_id,
        cluster=cell.cluster,
        vendor=cell.vendor,
        band_mhz=cell.band_mhz,
        dl_bytes_total=int(row["dl_bytes_total"]),
        prb_util_raw=parse_optional_float(row["prb_util"]),
        rrc_conn=int(row["rrc_conn"]),
        drop_calls=int(row["drop_calls"]),
        call_attempts=int(row["call_attempts"]),
        avail_sec=int(row["avail_sec"]),
    )


def stream_kpi_readings(
    kpi_csv_path: str | Path,
    cell_lookup: dict[str, CellMetadata],
) -> Iterator[CleanReading]:
    """Yield CleanReading objects sequentially from kpi_5min.csv without loading it into memory."""
    with open(kpi_csv_path, mode="r", newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            yield parse_kpi_row(row, cell_lookup)
