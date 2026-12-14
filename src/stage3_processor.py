"""Stage 3 processor: cell down-run detection, site-level merging, and maintenance classification."""

from dataclasses import dataclass
from datetime import datetime, timezone
import logging
import time

from pymongo import ASCENDING

from src.config import Settings
from src.incidents import (
    classify_incident,
    detect_cell_down_runs,
    load_maintenance_windows,
    merge_site_incidents,
)
from src.metadata import load_cell_metadata
from src.storage import get_mongo_client, sync_incidents, update_summary_stage3

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Stage3Result:
    """Summary metrics returned after running Stage 3 incident detection."""

    cell_incidents_count: int
    site_incidents_count: int
    planned_incidents_count: int
    unplanned_incidents_count: int
    decommissioned_cells_count: int
    stale_removed_count: int
    elapsed_seconds: float


def build_incident_id(site_id: str, start_ts: datetime, end_ts: datetime) -> str:
    """Construct a deterministic unique identifier for a merged site incident."""
    return (
        f"{site_id}_"
        f"{start_ts.strftime('%Y%m%dT%H%M%SZ')}_"
        f"{end_ts.strftime('%Y%m%dT%H%M%SZ')}"
    )


def run_stage3_incidents(
    settings: Settings,
    cursor_batch_size: int = 4000,
) -> Stage3Result:
    """Detect cell incidents, merge overlapping site intervals, classify vs maintenance, and persist."""
    start_time = time.perf_counter()

    cell_metadata = load_cell_metadata(settings.cells_csv_path)
    decommissioned_at_by_cell = {
        cell_id: meta.decommissioned_at for cell_id, meta in cell_metadata.items()
    }
    decommissioned_cells_count = sum(
        1 for dt in decommissioned_at_by_cell.values() if dt is not None
    )
    maintenance_by_site = load_maintenance_windows(settings.maintenance_csv_path)

    client = get_mongo_client(settings.mongo_uri)
    try:
        db = client[settings.mongo_db_name]
        readings_col = db["readings"]

        # Stream readings sorted by (cell_id, ts) via the existing uniq_cell_ts index.
        cursor = (
            readings_col.find(
                {},
                {
                    "_id": 0,
                    "cell_id": 1,
                    "site_id": 1,
                    "ts": 1,
                    "avail_sec": 1,
                },
            )
            .sort([("cell_id", ASCENDING), ("ts", ASCENDING)])
            .batch_size(cursor_batch_size)
        )

        cell_incidents = detect_cell_down_runs(
            cursor,
            decommissioned_at_by_cell,
            min_consecutive_slots=settings.incident_min_consecutive_slots,
        )
        merged_site_incidents = merge_site_incidents(cell_incidents)

        incident_docs: list[dict] = []
        planned_count = 0
        unplanned_count = 0

        for inc in merged_site_incidents:
            classification, ticket = classify_incident(
                inc["site_id"],
                inc["start_ts"],
                inc["end_ts"],
                maintenance_by_site,
            )
            if classification == "planned":
                planned_count += 1
            else:
                unplanned_count += 1

            incident_docs.append(
                {
                    "incident_id": build_incident_id(
                        inc["site_id"], inc["start_ts"], inc["end_ts"]
                    ),
                    "site_id": inc["site_id"],
                    "start_ts": inc["start_ts"],
                    "end_ts": inc["end_ts"],
                    "duration_minutes": inc["duration_minutes"],
                    "classification": classification,
                    "maintenance_ticket": ticket,
                    "contributing_cell_ids": inc["contributing_cell_ids"],
                    "cell_incidents": inc["cell_incidents"],
                }
            )

        now_utc = datetime.now(timezone.utc)
        stale_removed = sync_incidents(db, incident_docs, now_utc)
        update_summary_stage3(
            db,
            {
                "cell_incidents_count": len(cell_incidents),
                "site_incidents_count": len(incident_docs),
                "planned_incidents_count": planned_count,
                "unplanned_incidents_count": unplanned_count,
                "decommissioned_cells_count": decommissioned_cells_count,
                "stage3_updated_at": now_utc,
            },
        )

        elapsed = time.perf_counter() - start_time
        logger.info(
            "Stage 3 finished: cell_incidents=%d site_incidents=%d "
            "planned=%d unplanned=%d stale_removed=%d elapsed=%.2fs",
            len(cell_incidents),
            len(incident_docs),
            planned_count,
            unplanned_count,
            stale_removed,
            elapsed,
        )

        return Stage3Result(
            cell_incidents_count=len(cell_incidents),
            site_incidents_count=len(incident_docs),
            planned_incidents_count=planned_count,
            unplanned_incidents_count=unplanned_count,
            decommissioned_cells_count=decommissioned_cells_count,
            stale_removed_count=stale_removed,
            elapsed_seconds=elapsed,
        )
    finally:
        client.close()
