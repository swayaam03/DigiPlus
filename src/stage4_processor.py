"""Stage 4 processor: Day 1 vs Day 2 sleeping-cell detection, reporting, and MongoDB sync."""

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import logging
import time

from pymongo import ASCENDING

from src.config import Settings
from src.metadata import load_cell_metadata
from src.sleeping_cells import (
    CandidateWindow,
    SleepingCellConfig,
    compute_valid_five_minute_traffic,
    detect_sleeping_cells,
)
from src.storage import get_mongo_client, sync_sleeping_cells, update_summary_stage4

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Stage4Result:
    """Summary metrics returned after running Stage 4 sleeping-cell detection."""

    confirmed_windows: list[CandidateWindow]
    near_miss_windows: list[CandidateWindow]
    confirmed_cell_ids: list[str]
    stale_removed_count: int
    elapsed_seconds: float


def build_sleeping_detection_id(cell_id: str, start: datetime, end: datetime) -> str:
    """Construct a deterministic MongoDB _id for a sleeping-cell detection window."""
    return (
        f"{cell_id}_"
        f"{start.strftime('%Y%m%dT%H%M%SZ')}_"
        f"{end.strftime('%Y%m%dT%H%M%SZ')}"
    )


def sleeping_config_from_settings(settings: Settings) -> SleepingCellConfig:
    """Build a SleepingCellConfig from application Settings."""
    return SleepingCellConfig(
        slot_minutes=settings.sleeping_slot_minutes,
        traffic_ratio_threshold=settings.sleeping_traffic_ratio_threshold,
        min_day1_busy_traffic_bytes=settings.sleeping_min_day1_busy_traffic_bytes,
        min_consecutive_slots=settings.sleeping_min_consecutive_slots,
        min_near_miss_slots=settings.sleeping_min_near_miss_slots,
        peer_min_avg_traffic_bytes=settings.sleeping_peer_min_avg_traffic_bytes,
        min_active_peers=settings.sleeping_min_active_peers,
        min_active_peer_ratio=settings.sleeping_min_active_peer_ratio,
    )


def format_candidate_report(candidates: list[CandidateWindow]) -> str:
    """Format every confirmed candidate and near miss for clear console inspection."""
    if not candidates:
        return "No confirmed sleeping-cell candidates or near misses detected."

    lines: list[str] = ["\n=== Stage 4 Candidate & Near-Miss Inspection ==="]
    for idx, c in enumerate(candidates, start=1):
        peer_summary = ", ".join(
            f"{p['cell_id']}: avg={p['avg_traffic_bytes']:,.0f} B "
            f"({'ACTIVE' if p['is_active'] else 'QUIET'}, {p['valid_slots']} slots)"
            for p in c.peer_evidence["peers"]
        ) or "none"
        lines.append(
            f"[{idx}] {c.classification.upper()} | cell={c.cell_id} site={c.site_id} | "
            f"{c.start.strftime('%Y-%m-%d %H:%M')}Z -> {c.end.strftime('%H:%M')}Z "
            f"({c.consecutive_slots} slots, {c.duration_minutes} min) | "
            f"decommissioned={c.is_decommissioned}"
        )
        lines.append(
            f"    Traffic: Day1 total={c.day1_traffic_bytes:,} B (avg={c.day1_average_traffic_bytes:,.2f} B/slot) | "
            f"Day2 total={c.day2_traffic_bytes:,} B (avg={c.day2_average_traffic_bytes:,.2f} B/slot) | "
            f"ratio={c.traffic_ratio:.6f}"
        )
        lines.append(
            f"    RRC Conn: Day1 total={c.rrc_conn_evidence['day1_total']} (avg={c.rrc_conn_evidence['day1_avg']}) -> "
            f"Day2 total={c.rrc_conn_evidence['day2_total']} (avg={c.rrc_conn_evidence['day2_avg']}) | "
            f"Call Attempts: Day1 total={c.call_attempts_evidence['day1_total']} (avg={c.call_attempts_evidence['day1_avg']}) -> "
            f"Day2 total={c.call_attempts_evidence['day2_total']} (avg={c.call_attempts_evidence['day2_avg']})"
        )
        lines.append(
            f"    Peers ({c.peer_evidence['active_peers']}/{c.peer_evidence['total_peers']} active): {peer_summary}"
        )
        lines.append(f"    Reason: {c.reason}")

    return "\n".join(lines)


def run_stage4_sleeping_cells(
    settings: Settings,
    cursor_batch_size: int = 4000,
    print_report: bool = True,
    day2_start: datetime | None = None,
) -> Stage4Result:
    """Detect confirmed sleeping cells and near misses, print inspection report, and persist."""
    start_time = time.perf_counter()

    cell_metadata = load_cell_metadata(settings.cells_csv_path)
    config = sleeping_config_from_settings(settings)

    client = get_mongo_client(settings.mongo_uri)
    try:
        db = client[settings.mongo_db_name]
        readings_col = db["readings"]

        cursor = (
            readings_col.find(
                {},
                {
                    "_id": 0,
                    "cell_id": 1,
                    "site_id": 1,
                    "ts": 1,
                    "dl_bytes_total": 1,
                    "avail_sec": 1,
                    "rrc_conn": 1,
                    "call_attempts": 1,
                },
            )
            .sort([("cell_id", ASCENDING), ("ts", ASCENDING)])
            .batch_size(cursor_batch_size)
        )

        traffic_by_cell = compute_valid_five_minute_traffic(
            cursor,
            slot_minutes=config.slot_minutes,
        )
        all_candidates = detect_sleeping_cells(
            traffic_by_cell=traffic_by_cell,
            cell_metadata=cell_metadata,
            config=config,
            day2_start=day2_start,
        )

        confirmed = [c for c in all_candidates if c.classification == "confirmed"]
        near_misses = [c for c in all_candidates if c.classification == "near_miss"]
        confirmed_cell_ids = sorted({c.cell_id for c in confirmed})

        if print_report:
            print(format_candidate_report(all_candidates))

        thresholds_dict = asdict(config)
        sleeping_docs = [
            {
                "_id": build_sleeping_detection_id(c.cell_id, c.start, c.end),
                "cell_id": c.cell_id,
                "site_id": c.site_id,
                "start": c.start,
                "end": c.end,
                "duration_minutes": c.duration_minutes,
                "consecutive_slots": c.consecutive_slots,
                "day1_traffic_bytes": c.day1_traffic_bytes,
                "day2_traffic_bytes": c.day2_traffic_bytes,
                "day1_average_traffic_bytes": c.day1_average_traffic_bytes,
                "day2_average_traffic_bytes": c.day2_average_traffic_bytes,
                "traffic_ratio": c.traffic_ratio,
                "rrc_conn_evidence": c.rrc_conn_evidence,
                "call_attempts_evidence": c.call_attempts_evidence,
                "peer_evidence": c.peer_evidence,
                "is_decommissioned": c.is_decommissioned,
                "reason": c.reason,
                "thresholds": thresholds_dict,
            }
            for c in confirmed
        ]

        now_utc = datetime.now(timezone.utc)
        stale_removed = sync_sleeping_cells(db, sleeping_docs, now_utc)
        update_summary_stage4(
            db,
            {
                "sleeping_cells_count": len(confirmed_cell_ids),
                "sleeping_cell_ids": confirmed_cell_ids,
                "sleeping_cells_csv": ",".join(confirmed_cell_ids),
                "sleeping_windows_count": len(confirmed),
                "near_miss_windows_count": len(near_misses),
                "stage4_updated_at": now_utc,
            },
        )

        elapsed = time.perf_counter() - start_time
        logger.info(
            "Stage 4 finished: confirmed_cells=%d confirmed_windows=%d near_misses=%d "
            "stale_removed=%d elapsed=%.2fs",
            len(confirmed_cell_ids),
            len(confirmed),
            len(near_misses),
            stale_removed,
            elapsed,
        )

        return Stage4Result(
            confirmed_windows=confirmed,
            near_miss_windows=near_misses,
            confirmed_cell_ids=confirmed_cell_ids,
            stale_removed_count=stale_removed,
            elapsed_seconds=elapsed,
        )
    finally:
        client.close()
