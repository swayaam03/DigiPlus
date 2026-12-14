"""Pure business-rule functions for Stage 3: down slots (R4), incidents & site merging (R5), and maintenance classification (R6)."""

from collections import defaultdict
from collections.abc import Iterable
import csv
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

SLOT_DURATION = timedelta(minutes=5)
MIN_CONSECUTIVE_DOWN_SLOTS = 3
IST_OFFSET = timedelta(hours=5, minutes=30)


@dataclass(frozen=True, slots=True)
class CellIncident:
    """Contiguous cell-level outage [start_ts, end_ts) built from >= 3 consecutive down slots (default)."""

    cell_id: str
    site_id: str
    start_ts: datetime
    end_ts: datetime
    duration_minutes: int
    slot_count: int


@dataclass(frozen=True, slots=True)
class MaintenanceWindow:
    """Planned site maintenance window converted from IST to UTC."""

    ticket: str
    site_id: str
    activity: str
    start_utc: datetime
    end_utc: datetime


def ensure_utc(dt: datetime) -> datetime:
    """Normalize a datetime (naive UTC from MongoDB or aware) to timezone-aware UTC."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def is_down_slot(avail_sec: int | None) -> bool:
    """R4: A cell is down ONLY when avail_sec == 0 (missing readings are not down)."""
    return avail_sec == 0


def is_before_decommissioning(
    slot_ts: datetime,
    decommissioned_at: datetime | None,
) -> bool:
    """Return True if the slot starts strictly before the cell's decommissioning timestamp."""
    if decommissioned_at is None:
        return True
    return ensure_utc(slot_ts) < ensure_utc(decommissioned_at)


def is_valid_incident(
    down_slot_count: int,
    min_slots: int = MIN_CONSECUTIVE_DOWN_SLOTS,
) -> bool:
    """R5: An incident requires at least three consecutive down slots (configurable via min_slots)."""
    return down_slot_count >= min_slots


def finalize_down_run(
    cell_id: str,
    site_id: str,
    run_slots: list[datetime],
    min_slots: int = MIN_CONSECUTIVE_DOWN_SLOTS,
) -> CellIncident | None:
    """Convert a contiguous list of down-slot timestamps into a CellIncident if valid."""
    if not is_valid_incident(len(run_slots), min_slots=min_slots):
        return None

    start_ts = ensure_utc(run_slots[0])
    end_ts = ensure_utc(run_slots[-1]) + SLOT_DURATION
    duration_minutes = int((end_ts - start_ts).total_seconds() // 60)

    return CellIncident(
        cell_id=cell_id,
        site_id=site_id,
        start_ts=start_ts,
        end_ts=end_ts,
        duration_minutes=duration_minutes,
        slot_count=len(run_slots),
    )


def detect_cell_down_runs(
    readings: Iterable[dict],
    decommissioned_at_by_cell: dict[str, datetime | None] | None = None,
    min_consecutive_slots: int = MIN_CONSECUTIVE_DOWN_SLOTS,
) -> list[CellIncident]:
    """Detect all cell-level incidents from a stream of readings sorted by (cell_id, ts).

    Normal slots (avail_sec > 0), missing slots (timestamp gap != 5 minutes), and
    readings at or after decommissioned_at all break any active consecutive down run.
    """
    incidents: list[CellIncident] = []
    decomm_map = decommissioned_at_by_cell or {}

    current_cell_id: str | None = None
    current_site_id: str | None = None
    run_slots: list[datetime] = []

    def _flush_run() -> None:
        if current_cell_id is not None and current_site_id is not None and run_slots:
            inc = finalize_down_run(
                current_cell_id,
                current_site_id,
                run_slots,
                min_slots=min_consecutive_slots,
            )
            if inc is not None:
                incidents.append(inc)
        run_slots.clear()

    for doc in readings:
        cell_id = doc["cell_id"]
        site_id = doc["site_id"]
        slot_ts = ensure_utc(doc["ts"])
        avail_sec = doc.get("avail_sec")

        if cell_id != current_cell_id:
            _flush_run()
            current_cell_id = cell_id
            current_site_id = site_id

        decomm_at = decomm_map.get(cell_id)
        if not is_before_decommissioning(slot_ts, decomm_at):
            _flush_run()
            continue

        if not is_down_slot(avail_sec):
            _flush_run()
            continue

        if not run_slots or slot_ts == run_slots[-1] + SLOT_DURATION:
            run_slots.append(slot_ts)
        else:
            # Missing slot / timestamp gap breaks the consecutive run.
            _flush_run()
            run_slots.append(slot_ts)

    _flush_run()
    return incidents


def intervals_overlap(
    start_a: datetime,
    end_a: datetime,
    start_b: datetime,
    end_b: datetime,
) -> bool:
    """R5: Half-open [start, end) overlap check. Touching intervals return False."""
    return start_a < end_b and start_b < end_a


def merge_site_incidents(cell_incidents: list[CellIncident]) -> list[dict]:
    """R5: Merge overlapping cell-level incidents belonging to the same site_id."""
    by_site: dict[str, list[CellIncident]] = defaultdict(list)
    for inc in cell_incidents:
        by_site[inc.site_id].append(inc)

    merged_results: list[dict] = []

    for site_id in sorted(by_site.keys()):
        sorted_incs = sorted(
            by_site[site_id],
            key=lambda x: (x.start_ts, x.end_ts, x.cell_id),
        )
        if not sorted_incs:
            continue

        group_start = sorted_incs[0].start_ts
        group_end = sorted_incs[0].end_ts
        group_cells: list[CellIncident] = [sorted_incs[0]]

        def _build_merged(
            sid: str,
            start_ts: datetime,
            end_ts: datetime,
            members: list[CellIncident],
        ) -> dict:
            return {
                "site_id": sid,
                "start_ts": start_ts,
                "end_ts": end_ts,
                "duration_minutes": int((end_ts - start_ts).total_seconds() // 60),
                "contributing_cell_ids": sorted({m.cell_id for m in members}),
                "cell_incidents": [
                    {
                        "cell_id": m.cell_id,
                        "start_ts": m.start_ts,
                        "end_ts": m.end_ts,
                        "duration_minutes": m.duration_minutes,
                        "slot_count": m.slot_count,
                    }
                    for m in members
                ],
            }

        for inc in sorted_incs[1:]:
            if intervals_overlap(group_start, group_end, inc.start_ts, inc.end_ts):
                if inc.end_ts > group_end:
                    group_end = inc.end_ts
                group_cells.append(inc)
            else:
                merged_results.append(
                    _build_merged(site_id, group_start, group_end, group_cells)
                )
                group_start = inc.start_ts
                group_end = inc.end_ts
                group_cells = [inc]

        merged_results.append(
            _build_merged(site_id, group_start, group_end, group_cells)
        )

    return merged_results


def convert_ist_to_utc(ist_str: str) -> datetime:
    """R6: Parse an IST timestamp string and convert to timezone-aware UTC (IST - 5h30m)."""
    cleaned = ist_str.strip()
    naive_ist = datetime.fromisoformat(cleaned)
    if naive_ist.tzinfo is not None:
        raise ValueError(f"Expected naive IST timestamp, got timezone-aware: {ist_str!r}")
    return (naive_ist - IST_OFFSET).replace(tzinfo=timezone.utc)


def load_maintenance_windows(
    maintenance_csv_path: str | Path,
) -> dict[str, list[MaintenanceWindow]]:
    """Load maintenance.csv, convert IST windows to UTC, and group by site_id."""
    windows_by_site: dict[str, list[MaintenanceWindow]] = defaultdict(list)
    with open(maintenance_csv_path, mode="r", newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            window = MaintenanceWindow(
                ticket=row["ticket"].strip(),
                site_id=row["site_id"].strip(),
                activity=row["activity"].strip(),
                start_utc=convert_ist_to_utc(row["start_ist"]),
                end_utc=convert_ist_to_utc(row["end_ist"]),
            )
            windows_by_site[window.site_id].append(window)
    return dict(windows_by_site)


def is_fully_inside_maintenance(
    incident_start: datetime,
    incident_end: datetime,
    window: MaintenanceWindow,
) -> bool:
    """R6: Return True only when [incident_start, incident_end) fits inside [start_utc, end_utc)."""
    start_utc = ensure_utc(incident_start)
    end_utc = ensure_utc(incident_end)
    return start_utc >= window.start_utc and end_utc <= window.end_utc


def classify_incident(
    site_id: str,
    incident_start: datetime,
    incident_end: datetime,
    maintenance_by_site: dict[str, list[MaintenanceWindow]],
) -> tuple[str, str | None]:
    """R6: Classify a merged site-level incident as 'planned' or 'unplanned'."""
    for window in maintenance_by_site.get(site_id, ()):
        if is_fully_inside_maintenance(incident_start, incident_end, window):
            return "planned", window.ticket
    return "unplanned", None
