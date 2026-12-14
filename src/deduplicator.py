"""Slot buffering, duplicate resolution (R1), and watermark finalization (R2)."""

from datetime import datetime
import logging

from src.models import CleanReading

logger = logging.getLogger(__name__)


def resolve_duplicate(
    existing: CleanReading | None,
    candidate: CleanReading,
) -> CleanReading:
    """R1: Keep the reading with the highest ingest_seq for a (cell_id, ts) slot."""
    if existing is None or candidate.ingest_seq > existing.ingest_seq:
        return candidate
    return existing


def is_slot_finalized(
    slot_ts: datetime,
    newest_observed_ts: datetime,
    watermark_seconds: int = 7200,
) -> bool:
    """R2: Return True only when slot_ts is strictly more than watermark_seconds older than newest_observed_ts."""
    age_seconds = (newest_observed_ts - slot_ts).total_seconds()
    return age_seconds > watermark_seconds


class SlotBuffer:
    """Per-worker buffer holding unfinalized 5-minute slots up to the 2-hour watermark."""

    def __init__(self, watermark_seconds: int = 7200) -> None:
        self.watermark_seconds = watermark_seconds
        self.newest_observed_ts: datetime | None = None
        self._slots: dict[datetime, dict[str, CleanReading]] = {}
        self._finalized_slots: set[datetime] = set()
        self.duplicates_resolved: int = 0
        self.late_after_finalize: int = 0

    def add(self, reading: CleanReading) -> None:
        """Insert a reading into its slot bucket, resolving duplicates by highest ingest_seq."""
        if self.newest_observed_ts is None or reading.ts > self.newest_observed_ts:
            self.newest_observed_ts = reading.ts

        if reading.ts in self._finalized_slots:
            # Defensive guard: only triggered if a row arrives beyond the configured watermark.
            self.late_after_finalize += 1
            logger.warning(
                "Reading arrived for already-finalized slot ts=%s cell_id=%s ingest_seq=%s",
                reading.ts.isoformat(),
                reading.cell_id,
                reading.ingest_seq,
            )

        cell_map = self._slots.setdefault(reading.ts, {})
        existing = cell_map.get(reading.cell_id)
        if existing is not None:
            self.duplicates_resolved += 1
        cell_map[reading.cell_id] = resolve_duplicate(existing, reading)

    def pop_finalized(self, flush_all: bool = False) -> list[CleanReading]:
        """Extract finalized readings in chronological order.

        When flush_all=True (at EOF), every remaining buffered slot is emitted
        in chronological order.
        """
        if not self._slots or self.newest_observed_ts is None:
            return []

        ready_timestamps = [
            slot_ts
            for slot_ts in sorted(self._slots.keys())
            if flush_all
            or is_slot_finalized(slot_ts, self.newest_observed_ts, self.watermark_seconds)
        ]

        finalized: list[CleanReading] = []
        for slot_ts in ready_timestamps:
            cell_map = self._slots.pop(slot_ts)
            self._finalized_slots.add(slot_ts)
            for cell_id in sorted(cell_map.keys()):
                finalized.append(cell_map[cell_id])

        return finalized
