"""Pure business-rule functions for Stage 4: sleeping-cell detection and near-miss classification."""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from src.incidents import ensure_utc, is_before_decommissioning
from src.metrics import calculate_traffic_delta
from src.models import CellMetadata

EXPECTED_AVAIL_SEC = 300


@dataclass(frozen=True, slots=True)
class SlotTrafficRecord:
    """One slot's availability, supporting counters, and strict 5-minute valid traffic."""

    ts: datetime
    avail_sec: int
    valid_traffic_bytes: int | None
    rrc_conn: int
    call_attempts: int


@dataclass(frozen=True, slots=True)
class SleepingCellConfig:
    """Configurable thresholds controlling sleeping-cell detection."""

    slot_minutes: int = 5
    traffic_ratio_threshold: float = 0.05
    min_day1_busy_traffic_bytes: int = 50_000_000
    min_consecutive_slots: int = 6
    min_near_miss_slots: int = 2
    peer_min_avg_traffic_bytes: int = 25_000_000
    min_active_peers: int = 1
    min_active_peer_ratio: float = 0.5


@dataclass(frozen=True, slots=True)
class CandidateWindow:
    """Detected sleeping-cell candidate or near miss with full supporting evidence."""

    cell_id: str
    site_id: str
    start: datetime
    end: datetime
    duration_minutes: int
    consecutive_slots: int
    day1_traffic_bytes: int
    day2_traffic_bytes: int
    day1_average_traffic_bytes: float
    day2_average_traffic_bytes: float
    traffic_ratio: float
    rrc_conn_evidence: dict
    call_attempts_evidence: dict
    peer_evidence: dict
    is_decommissioned: bool
    classification: str  # "confirmed" or "near_miss"
    reason: str


def compute_valid_five_minute_traffic(
    readings: Iterable[dict],
    slot_minutes: int = 5,
) -> dict[str, dict[datetime, SlotTrafficRecord]]:
    """Compute strict 5-minute traffic deltas without interpolating across missing slots.

    Input readings must be ordered chronologically per cell (cell_id, ts).
    If the immediately previous slot (ts - slot_minutes) is missing, valid_traffic_bytes
    is None and must not be used as sleeping-cell evidence.
    """
    slot_delta = timedelta(minutes=slot_minutes)
    traffic_by_cell: dict[str, dict[datetime, SlotTrafficRecord]] = defaultdict(dict)
    prev_by_cell: dict[str, tuple[datetime, int]] = {}

    for doc in readings:
        cell_id = doc["cell_id"]
        slot_ts = ensure_utc(doc["ts"])
        dl_total = int(doc["dl_bytes_total"])
        avail_sec = int(doc["avail_sec"])
        rrc_conn = int(doc.get("rrc_conn", 0))
        call_attempts = int(doc.get("call_attempts", 0))

        prev = prev_by_cell.get(cell_id)
        if prev is not None and (slot_ts - prev[0]) == slot_delta:
            valid_traffic = calculate_traffic_delta(dl_total, prev[1])
        else:
            valid_traffic = None

        traffic_by_cell[cell_id][slot_ts] = SlotTrafficRecord(
            ts=slot_ts,
            avail_sec=avail_sec,
            valid_traffic_bytes=valid_traffic,
            rrc_conn=rrc_conn,
            call_attempts=call_attempts,
        )
        prev_by_cell[cell_id] = (slot_ts, dl_total)

    return dict(traffic_by_cell)


def is_low_ratio_day2_slot(
    day2_traffic: int | None,
    day1_traffic: int | None,
    ratio_threshold: float,
) -> bool:
    """Return True when both Day 1 and Day 2 have valid traffic and Day 2 < ratio * Day 1."""
    if day2_traffic is None or day1_traffic is None or day1_traffic <= 0:
        return False
    return day2_traffic < (ratio_threshold * day1_traffic)


def evaluate_site_peers(
    target_cell_id: str,
    site_id: str,
    slot_timestamps: list[datetime],
    site_to_cells: dict[str, list[str]],
    traffic_by_cell: dict[str, dict[datetime, SlotTrafficRecord]],
    decommissioned_at_by_cell: dict[str, datetime | None],
    config: SleepingCellConfig,
) -> dict:
    """Evaluate whether non-self peer cells on the same site carried active traffic."""
    peer_ids = sorted(cid for cid in site_to_cells.get(site_id, []) if cid != target_cell_id)
    total_peers = len(peer_ids)

    if total_peers == 0:
        return {
            "total_peers": 0,
            "active_peers": 0,
            "active_peer_ratio": 0.0,
            "passed": False,
            "peers": [],
        }

    peer_details: list[dict] = []
    active_peers = 0

    for peer_id in peer_ids:
        peer_slots = traffic_by_cell.get(peer_id, {})
        peer_decomm = decommissioned_at_by_cell.get(peer_id)
        valid_values: list[int] = []

        for ts in slot_timestamps:
            if not is_before_decommissioning(ts, peer_decomm):
                continue
            rec = peer_slots.get(ts)
            if rec is not None and rec.valid_traffic_bytes is not None:
                valid_values.append(rec.valid_traffic_bytes)

        total_bytes = sum(valid_values)
        avg_bytes = (total_bytes / len(valid_values)) if valid_values else 0.0
        is_active = bool(valid_values) and avg_bytes >= config.peer_min_avg_traffic_bytes
        if is_active:
            active_peers += 1

        peer_details.append(
            {
                "cell_id": peer_id,
                "valid_slots": len(valid_values),
                "total_traffic_bytes": total_bytes,
                "avg_traffic_bytes": round(avg_bytes, 2),
                "is_active": is_active,
            }
        )

    active_ratio = active_peers / total_peers
    passed = (
        active_peers >= config.min_active_peers
        and active_ratio >= config.min_active_peer_ratio
    )

    return {
        "total_peers": total_peers,
        "active_peers": active_peers,
        "active_peer_ratio": round(active_ratio, 4),
        "passed": passed,
        "peers": peer_details,
    }


def _build_counter_evidence(
    day1_records: list[SlotTrafficRecord],
    day2_records: list[SlotTrafficRecord],
    attr_name: str,
) -> dict:
    """Summarize Day 1 and Day 2 supporting evidence for rrc_conn or call_attempts."""
    d1_vals = [getattr(r, attr_name) for r in day1_records]
    d2_vals = [getattr(r, attr_name) for r in day2_records]
    d1_total = sum(d1_vals)
    d2_total = sum(d2_vals)
    count = len(day2_records)
    return {
        "day1_total": d1_total,
        "day2_total": d2_total,
        "day1_avg": round(d1_total / count, 2) if count else 0.0,
        "day2_avg": round(d2_total / count, 2) if count else 0.0,
        "day1_values": d1_vals,
        "day2_values": d2_vals,
    }


def _build_candidate_window(
    cell_meta: CellMetadata,
    day1_records: list[SlotTrafficRecord],
    day2_records: list[SlotTrafficRecord],
    site_to_cells: dict[str, list[str]],
    traffic_by_cell: dict[str, dict[datetime, SlotTrafficRecord]],
    decommissioned_at_by_cell: dict[str, datetime | None],
    config: SleepingCellConfig,
    classification: str,
    reason: str,
    peer_evidence: dict | None = None,
) -> CandidateWindow:
    """Construct a CandidateWindow from aligned Day 1 and Day 2 slot records."""
    slot_delta = timedelta(minutes=config.slot_minutes)
    start_ts = day2_records[0].ts
    end_ts = day2_records[-1].ts + slot_delta
    count = len(day2_records)
    duration_minutes = int((end_ts - start_ts).total_seconds() // 60)

    d1_total = sum(r.valid_traffic_bytes or 0 for r in day1_records)
    d2_total = sum(r.valid_traffic_bytes or 0 for r in day2_records)
    d1_avg = d1_total / count
    d2_avg = d2_total / count
    ratio = (d2_total / d1_total) if d1_total > 0 else 0.0

    if peer_evidence is None:
        peer_evidence = evaluate_site_peers(
            target_cell_id=cell_meta.cell_id,
            site_id=cell_meta.site_id,
            slot_timestamps=[r.ts for r in day2_records],
            site_to_cells=site_to_cells,
            traffic_by_cell=traffic_by_cell,
            decommissioned_at_by_cell=decommissioned_at_by_cell,
            config=config,
        )

    return CandidateWindow(
        cell_id=cell_meta.cell_id,
        site_id=cell_meta.site_id,
        start=start_ts,
        end=end_ts,
        duration_minutes=duration_minutes,
        consecutive_slots=count,
        day1_traffic_bytes=d1_total,
        day2_traffic_bytes=d2_total,
        day1_average_traffic_bytes=round(d1_avg, 2),
        day2_average_traffic_bytes=round(d2_avg, 2),
        traffic_ratio=round(ratio, 6),
        rrc_conn_evidence=_build_counter_evidence(day1_records, day2_records, "rrc_conn"),
        call_attempts_evidence=_build_counter_evidence(
            day1_records, day2_records, "call_attempts"
        ),
        peer_evidence=peer_evidence,
        is_decommissioned=cell_meta.decommissioned_at is not None,
        classification=classification,
        reason=reason,
    )


def detect_sleeping_cells(
    traffic_by_cell: dict[str, dict[datetime, SlotTrafficRecord]],
    cell_metadata: dict[str, CellMetadata],
    config: SleepingCellConfig,
    day2_start: datetime | None = None,
) -> list[CandidateWindow]:
    """Detect confirmed sleeping-cell windows and near misses across all cells.

    - Groups consecutive qualifying busy-baseline slots (>= min_near_miss_slots) and
      validates both the consecutive-slot requirement and same-site peer activity.
    - Also reports >= min_consecutive_slots low-ratio runs where Day 1 failed the busy
      threshold as near misses so threshold separation is transparent.
    """
    slot_delta = timedelta(minutes=config.slot_minutes)
    site_to_cells: dict[str, list[str]] = defaultdict(list)
    decommissioned_at_by_cell: dict[str, datetime | None] = {}

    for cell_id, meta in cell_metadata.items():
        site_to_cells[meta.site_id].append(cell_id)
        decommissioned_at_by_cell[cell_id] = meta.decommissioned_at

    if day2_start is None:
        all_timestamps = [
            ts for cell_slots in traffic_by_cell.values() for ts in cell_slots.keys()
        ]
        if not all_timestamps:
            return []
        first_day = min(all_timestamps).replace(hour=0, minute=0, second=0, microsecond=0)
        day2_start = first_day + timedelta(days=1)

    day2_start = ensure_utc(day2_start)
    candidates: list[CandidateWindow] = []

    sorted_cells = sorted(
        cell_metadata.values(),
        key=lambda m: (m.site_id, m.cell_id),
    )

    for meta in sorted_cells:
        cell_slots = traffic_by_cell.get(meta.cell_id, {})
        if not cell_slots:
            continue

        day2_timestamps = sorted(ts for ts in cell_slots.keys() if ts >= day2_start)
        busy_run: list[tuple[SlotTrafficRecord, SlotTrafficRecord]] = []
        quiet_run: list[tuple[SlotTrafficRecord, SlotTrafficRecord]] = []

        def _flush_busy_run() -> None:
            if len(busy_run) < config.min_near_miss_slots:
                busy_run.clear()
                return

            d1_recs = [pair[0] for pair in busy_run]
            d2_recs = [pair[1] for pair in busy_run]
            peer_ev = evaluate_site_peers(
                target_cell_id=meta.cell_id,
                site_id=meta.site_id,
                slot_timestamps=[r.ts for r in d2_recs],
                site_to_cells=site_to_cells,
                traffic_by_cell=traffic_by_cell,
                decommissioned_at_by_cell=decommissioned_at_by_cell,
                config=config,
            )

            failures: list[str] = []
            if len(busy_run) < config.min_consecutive_slots:
                failures.append(
                    f"insufficient consecutive slots ({len(busy_run)} < {config.min_consecutive_slots})"
                )
            if not peer_ev["passed"]:
                failures.append(
                    f"insufficient peer activity ({peer_ev['active_peers']}/{peer_ev['total_peers']} "
                    f"active peers >= {config.peer_min_avg_traffic_bytes:,} B)"
                )

            if failures:
                classification = "near_miss"
                reason = "; ".join(failures)
            else:
                classification = "confirmed"
                reason = (
                    f"Confirmed sleeping cell: {len(busy_run)} consecutive slots, "
                    f"Day2/Day1 ratio below {config.traffic_ratio_threshold:.0%}, "
                    f"{peer_ev['active_peers']}/{peer_ev['total_peers']} peers active"
                )

            candidates.append(
                _build_candidate_window(
                    cell_meta=meta,
                    day1_records=d1_recs,
                    day2_records=d2_recs,
                    site_to_cells=site_to_cells,
                    traffic_by_cell=traffic_by_cell,
                    decommissioned_at_by_cell=decommissioned_at_by_cell,
                    config=config,
                    classification=classification,
                    reason=reason,
                    peer_evidence=peer_ev,
                )
            )
            busy_run.clear()

        def _flush_quiet_run() -> None:
            # Only report long (>= min_consecutive_slots) low-ratio runs that had at least one sub-busy Day 1 slot.
            if len(quiet_run) >= config.min_consecutive_slots and any(
                (pair[0].valid_traffic_bytes or 0) < config.min_day1_busy_traffic_bytes
                for pair in quiet_run
            ):
                d1_recs = [pair[0] for pair in quiet_run]
                d2_recs = [pair[1] for pair in quiet_run]
                d1_avg = sum(r.valid_traffic_bytes or 0 for r in d1_recs) / len(d1_recs)
                reason = (
                    f"Day 1 not busy enough (avg {d1_avg:,.0f} B < "
                    f"threshold {config.min_day1_busy_traffic_bytes:,} B)"
                )
                candidates.append(
                    _build_candidate_window(
                        cell_meta=meta,
                        day1_records=d1_recs,
                        day2_records=d2_recs,
                        site_to_cells=site_to_cells,
                        traffic_by_cell=traffic_by_cell,
                        decommissioned_at_by_cell=decommissioned_at_by_cell,
                        config=config,
                        classification="near_miss",
                        reason=reason,
                    )
                )
            quiet_run.clear()

        for ts in day2_timestamps:
            if not is_before_decommissioning(ts, meta.decommissioned_at):
                _flush_busy_run()
                _flush_quiet_run()
                continue

            d2_rec = cell_slots[ts]
            d1_rec = cell_slots.get(ts - timedelta(days=1))

            is_low_ratio = (
                d2_rec.avail_sec == EXPECTED_AVAIL_SEC
                and d1_rec is not None
                and is_low_ratio_day2_slot(
                    d2_rec.valid_traffic_bytes,
                    d1_rec.valid_traffic_bytes,
                    config.traffic_ratio_threshold,
                )
            )

            if not is_low_ratio:
                _flush_busy_run()
                _flush_quiet_run()
                continue

            assert d1_rec is not None and d1_rec.valid_traffic_bytes is not None
            is_day1_busy = (
                d1_rec.valid_traffic_bytes >= config.min_day1_busy_traffic_bytes
            )

            if is_day1_busy:
                if busy_run and (ts - busy_run[-1][1].ts) != slot_delta:
                    _flush_busy_run()
                busy_run.append((d1_rec, d2_rec))
                # A pure busy window will be evaluated by _flush_busy_run; end any prior quiet run.
                _flush_quiet_run()
            else:
                _flush_busy_run()
                if quiet_run and (ts - quiet_run[-1][1].ts) != slot_delta:
                    _flush_quiet_run()
                quiet_run.append((d1_rec, d2_rec))

        _flush_busy_run()
        _flush_quiet_run()

    return sorted(candidates, key=lambda c: (c.site_id, c.cell_id, c.start))
