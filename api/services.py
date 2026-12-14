"""Read-only MongoDB query and presentation services for Stage 5 FastAPI endpoints."""

from collections import defaultdict
from datetime import datetime, timedelta

from pymongo import ASCENDING
from pymongo.database import Database

from api.schemas import (
    AnalyticsResponse,
    CellAnalyticsItem,
    CellIncidentRef,
    DataGapItem,
    DataGapsResponse,
    HeatmapResponse,
    HeatmapRow,
    HourlyMetricItem,
    IncidentItem,
    IncidentsResponse,
    PeerCellEvidenceItem,
    PrbBucketItem,
    SleepingCellItem,
    SleepingCellsResponse,
    SleepingWindowItem,
    SummaryResponse,
    VendorMetricItem,
    WorkerItem,
    WorkerSiteItem,
    WorkersResponse,
)
from api.time_utils import build_time_axis, ensure_utc, to_utc_iso
from src.config import Settings
from src.models import CellMetadata
from src.router import route_site_to_worker

EXPECTED_CELL_COUNT = 480
EXPECTED_SLOT_COUNT = 576
SLOT_MINUTES = 5
DATA_GAP_LABEL = "No data — not counted as an outage"

STATUS_MISSING = "0"
STATUS_UP = "1"
STATUS_DOWN = "2"
STATUS_PLANNED = "3"
STATUS_SLEEPING = "4"

STATUS_LEGEND = {
    STATUS_MISSING: "missing",
    STATUS_UP: "up",
    STATUS_DOWN: "down",
    STATUS_PLANNED: "planned",
    STATUS_SLEEPING: "sleeping",
}

STATUS_PRECEDENCE = [
    "missing (no reading exists for cell and slot; never inferred as down)",
    "planned (reading exists inside a stored planned maintenance incident)",
    "down (reading exists with avail_sec == 0 outside planned maintenance)",
    "sleeping (reading exists inside a confirmed Stage 4 sleeping-cell window)",
    "up (reading exists and is not planned, down, or sleeping)",
]


class SummaryNotFoundError(LookupError):
    """Raised when analytics_summary has not been populated yet."""


def _latest_timestamp_iso(summary_doc: dict) -> str | None:
    candidates = [
        summary_doc.get("stage4_updated_at"),
        summary_doc.get("stage3_updated_at"),
        summary_doc.get("updated_at"),
    ]
    valid = [ensure_utc(dt) for dt in candidates if dt is not None]
    return to_utc_iso(max(valid)) if valid else None


def get_summary(db: Database) -> SummaryResponse:
    """Return stored Stage 1-4 summary metrics without recalculating values."""
    doc = db["analytics_summary"].find_one({"_id": "kpi_summary"})
    if doc is None:
        raise SummaryNotFoundError(
            "Analytics summary not found in MongoDB. Run Stages 1-4 pipeline first."
        )

    minmax = list(
        db["readings"].aggregate(
            [{"$group": {"_id": None, "min_ts": {"$min": "$ts"}, "max_ts": {"$max": "$ts"}}}]
        )
    )
    dataset_start = to_utc_iso(minmax[0]["min_ts"]) if minmax and minmax[0].get("min_ts") else None
    dataset_end = (
        to_utc_iso(ensure_utc(minmax[0]["max_ts"]) + timedelta(minutes=SLOT_MINUTES))
        if minmax and minmax[0].get("max_ts")
        else None
    )

    return SummaryResponse(
        clean_readings=int(doc.get("readings_processed", 0)),
        total_traffic_bytes=int(doc.get("total_traffic_bytes", 0)),
        total_traffic_gb=float(doc.get("total_traffic_gb", 0.0)),
        unplanned_incidents=int(doc.get("unplanned_incidents_count", 0)),
        planned_incidents=int(doc.get("planned_incidents_count", 0)),
        total_site_incidents=int(doc.get("site_incidents_count", 0)),
        cell_incidents_count=int(doc.get("cell_incidents_count", 0)),
        mean_prb=float(doc.get("mean_prb", 0.0)),
        prb_readings_included=int(doc.get("prb_readings_included", 0)),
        counter_restarts=int(doc.get("counter_restarts", 0)),
        sleeping_cells_count=int(doc.get("sleeping_cells_count", 0)),
        sleeping_windows_count=int(doc.get("sleeping_windows_count", 0)),
        near_miss_windows_count=int(doc.get("near_miss_windows_count", 0)),
        decommissioned_cells_count=int(doc.get("decommissioned_cells_count", 0)),
        sleeping_cell_ids=list(doc.get("sleeping_cell_ids", [])),
        dataset_start_utc=dataset_start,
        dataset_end_utc=dataset_end,
        last_updated_utc=_latest_timestamp_iso(doc),
    )


def get_incidents(db: Database) -> IncidentsResponse:
    """Read stored site incidents, sorted unplanned-first then chronologically by start_ts."""
    docs = list(db["incidents"].find({}, {"_id": 0}))
    docs.sort(
        key=lambda d: (
            0 if d.get("classification") != "planned" else 1,
            ensure_utc(d["start_ts"]),
            d.get("site_id", ""),
        )
    )

    items: list[IncidentItem] = []
    unplanned_count = 0
    planned_count = 0

    for doc in docs:
        classification = doc.get("classification", "unplanned")
        if classification == "planned":
            planned_count += 1
        else:
            unplanned_count += 1

        affected_cells = list(doc.get("contributing_cell_ids", []))
        ticket = doc.get("maintenance_ticket")
        if classification == "planned" and ticket:
            reason = f"Planned maintenance ({ticket})"
        else:
            reason = f"Unplanned outage affecting {len(affected_cells)} cell(s)"

        cell_refs = [
            CellIncidentRef(
                cell_id=ci["cell_id"],
                start_ts=to_utc_iso(ci["start_ts"]),
                end_ts=to_utc_iso(ci["end_ts"]),
                duration_minutes=int(ci["duration_minutes"]),
                slot_count=int(ci["slot_count"]),
            )
            for ci in doc.get("cell_incidents", [])
        ]

        items.append(
            IncidentItem(
                incident_id=doc["incident_id"],
                site_id=doc["site_id"],
                affected_cells=affected_cells,
                start_ts=to_utc_iso(doc["start_ts"]),
                end_ts=to_utc_iso(doc["end_ts"]),
                duration_minutes=int(doc["duration_minutes"]),
                classification=classification,
                maintenance_ticket=ticket,
                reason=reason,
                cell_incidents=cell_refs,
            )
        )

    return IncidentsResponse(
        total_count=len(items),
        unplanned_count=unplanned_count,
        planned_count=planned_count,
        incidents=items,
    )


def _merge_interval_minutes(intervals: list[tuple[datetime, datetime]]) -> int:
    """Compute union duration in minutes so gaps between windows are never counted."""
    if not intervals:
        return 0
    ordered = sorted(intervals, key=lambda pair: (pair[0], pair[1]))
    total_seconds = 0.0
    cur_start, cur_end = ordered[0]
    for start, end in ordered[1:]:
        if start < cur_end:
            if end > cur_end:
                cur_end = end
        else:
            total_seconds += (cur_end - cur_start).total_seconds()
            cur_start, cur_end = start, end
    total_seconds += (cur_end - cur_start).total_seconds()
    return int(round(total_seconds / 60))


def get_sleeping_cells(db: Database) -> SleepingCellsResponse:
    """Aggregate stored sleeping_cells window documents into one entry per cell."""
    docs = list(db["sleeping_cells"].find({}))
    if not docs:
        return SleepingCellsResponse(cell_count=0, window_count=0, cells=[])

    grouped: dict[str, list[dict]] = defaultdict(list)
    for doc in docs:
        grouped[doc["cell_id"]].append(doc)

    cells_out: list[SleepingCellItem] = []
    for cell_id in sorted(grouped.keys()):
        cell_docs = sorted(grouped[cell_id], key=lambda d: ensure_utc(d["start"]))
        first_doc = cell_docs[0]
        site_id = first_doc["site_id"]

        windows: list[SleepingWindowItem] = []
        intervals: list[tuple[datetime, datetime]] = []
        d1_bytes = 0
        d2_bytes = 0
        total_slots = 0
        rrc_d1 = 0
        rrc_d2 = 0
        calls_d1 = 0
        calls_d2 = 0
        peer_totals: dict[str, dict] = {}

        for doc in cell_docs:
            start_dt = ensure_utc(doc["start"])
            end_dt = ensure_utc(doc["end"])
            intervals.append((start_dt, end_dt))
            slots = int(doc["consecutive_slots"])
            total_slots += slots
            d1_bytes += int(doc["day1_traffic_bytes"])
            d2_bytes += int(doc["day2_traffic_bytes"])

            rrc_ev = doc.get("rrc_conn_evidence", {})
            rrc_d1 += int(rrc_ev.get("day1_total", 0))
            rrc_d2 += int(rrc_ev.get("day2_total", 0))

            call_ev = doc.get("call_attempts_evidence", {})
            calls_d1 += int(call_ev.get("day1_total", 0))
            calls_d2 += int(call_ev.get("day2_total", 0))

            for peer in doc.get("peer_evidence", {}).get("peers", []):
                pid = peer["cell_id"]
                bucket = peer_totals.setdefault(
                    pid,
                    {"valid_slots": 0, "total_traffic_bytes": 0, "is_active": False},
                )
                bucket["valid_slots"] += int(peer.get("valid_slots", 0))
                bucket["total_traffic_bytes"] += int(peer.get("total_traffic_bytes", 0))
                bucket["is_active"] = bucket["is_active"] or bool(peer.get("is_active", False))

            windows.append(
                SleepingWindowItem(
                    window_id=str(doc["_id"]),
                    start=to_utc_iso(start_dt),
                    end=to_utc_iso(end_dt),
                    duration_minutes=int(doc["duration_minutes"]),
                    consecutive_slots=slots,
                    day1_traffic_bytes=int(doc["day1_traffic_bytes"]),
                    day2_traffic_bytes=int(doc["day2_traffic_bytes"]),
                    traffic_ratio=float(doc.get("traffic_ratio", 0.0)),
                    reason=str(doc.get("reason", "")),
                )
            )

        total_minutes = _merge_interval_minutes(intervals)
        d1_avg = round(d1_bytes / total_slots, 2) if total_slots else 0.0
        d2_avg = round(d2_bytes / total_slots, 2) if total_slots else 0.0
        ratio = round(d2_bytes / d1_bytes, 6) if d1_bytes > 0 else 0.0

        peers_out = [
            PeerCellEvidenceItem(
                cell_id=pid,
                valid_slots=pdata["valid_slots"],
                total_traffic_bytes=pdata["total_traffic_bytes"],
                avg_traffic_bytes=(
                    round(pdata["total_traffic_bytes"] / pdata["valid_slots"], 2)
                    if pdata["valid_slots"]
                    else 0.0
                ),
                is_active=pdata["is_active"],
            )
            for pid, pdata in sorted(peer_totals.items())
        ]
        peer_total = len(peers_out)
        peer_active = sum(1 for p in peers_out if p.is_active)
        peer_ratio = round(peer_active / peer_total, 4) if peer_total else 0.0

        reason = (
            first_doc.get("reason", "")
            if len(windows) == 1
            else (
                f"Confirmed sleeping cell across {len(windows)} windows "
                f"({total_slots} total slots, {total_minutes} min excluding gaps), "
                f"{peer_active}/{peer_total} peers active"
            )
        )

        cells_out.append(
            SleepingCellItem(
                cell_id=cell_id,
                site_id=site_id,
                first_start=to_utc_iso(intervals[0][0]),
                last_end=to_utc_iso(max(end for _, end in intervals)),
                total_sleeping_minutes=total_minutes,
                total_sleeping_slots=total_slots,
                window_count=len(windows),
                windows=windows,
                day1_traffic_bytes=d1_bytes,
                day2_traffic_bytes=d2_bytes,
                day1_average_traffic_bytes=d1_avg,
                day2_average_traffic_bytes=d2_avg,
                traffic_ratio=ratio,
                rrc_conn_day1_total=rrc_d1,
                rrc_conn_day2_total=rrc_d2,
                rrc_conn_day1_avg=round(rrc_d1 / total_slots, 2) if total_slots else 0.0,
                rrc_conn_day2_avg=round(rrc_d2 / total_slots, 2) if total_slots else 0.0,
                call_attempts_day1_total=calls_d1,
                call_attempts_day2_total=calls_d2,
                call_attempts_day1_avg=round(calls_d1 / total_slots, 2) if total_slots else 0.0,
                call_attempts_day2_avg=round(calls_d2 / total_slots, 2) if total_slots else 0.0,
                peer_total_count=peer_total,
                peer_active_count=peer_active,
                peer_active_ratio=peer_ratio,
                peers=peers_out,
                is_decommissioned=bool(first_doc.get("is_decommissioned", False)),
                reason=reason,
            )
        )

    cells_out.sort(key=lambda c: (c.site_id, c.cell_id))
    return SleepingCellsResponse(
        cell_count=len(cells_out),
        window_count=len(docs),
        cells=cells_out,
    )


def _expand_intervals_to_slot_indices(
    intervals: list[tuple[datetime, datetime]],
    slot_index: dict[datetime, int],
) -> set[int]:
    """Expand half-open [start, end) UTC intervals into matching slot indices."""
    indices: set[int] = set()
    step = timedelta(minutes=SLOT_MINUTES)
    for start_ts, end_ts in intervals:
        cur = ensure_utc(start_ts)
        end = ensure_utc(end_ts)
        while cur < end:
            idx = slot_index.get(cur)
            if idx is not None:
                indices.add(idx)
            cur += step
    return indices


def get_heatmap(
    db: Database,
    cell_metadata: dict[str, CellMetadata],
) -> HeatmapResponse:
    """Build compact cell x slot status matrix from stored readings, incidents, and sleeping cells."""
    ordered_cells = sorted(
        cell_metadata.values(),
        key=lambda m: (m.site_id, m.cell_id),
    )

    minmax = list(
        db["readings"].aggregate(
            [{"$group": {"_id": None, "min_ts": {"$min": "$ts"}, "max_ts": {"$max": "$ts"}}}]
        )
    )
    if not minmax or minmax[0].get("min_ts") is None:
        empty_rows = [
            HeatmapRow(
                cell_id=m.cell_id,
                site_id=m.site_id,
                cluster=m.cluster,
                vendor=m.vendor,
                band_mhz=m.band_mhz,
                cell_status=m.status,
                decommissioned_at=to_utc_iso(m.decommissioned_at) if m.decommissioned_at else None,
                statuses="",
            )
            for m in ordered_cells
        ]
        return HeatmapResponse(
            cell_count=len(empty_rows),
            slot_count=0,
            expected_cell_count=EXPECTED_CELL_COUNT,
            expected_slot_count=EXPECTED_SLOT_COUNT,
            dimensions_valid=False,
            slot_minutes=SLOT_MINUTES,
            status_legend=STATUS_LEGEND,
            status_precedence=STATUS_PRECEDENCE,
            time_axis=[],
            rows=empty_rows,
        )

    axis_dts = build_time_axis(minmax[0]["min_ts"], minmax[0]["max_ts"], SLOT_MINUTES)
    slot_index = {dt: idx for idx, dt in enumerate(axis_dts)}
    slot_count = len(axis_dts)
    time_axis = [to_utc_iso(dt) for dt in axis_dts]

    # Collect planned cell intervals from stored Stage 3 incidents.
    planned_intervals_by_cell: dict[str, list[tuple[datetime, datetime]]] = defaultdict(list)
    for inc in db["incidents"].find(
        {"classification": "planned"},
        {"_id": 0, "cell_incidents": 1, "contributing_cell_ids": 1, "start_ts": 1, "end_ts": 1},
    ):
        cell_incs = inc.get("cell_incidents") or []
        if cell_incs:
            for ci in cell_incs:
                planned_intervals_by_cell[ci["cell_id"]].append((ci["start_ts"], ci["end_ts"]))
        else:
            for cid in inc.get("contributing_cell_ids", []):
                planned_intervals_by_cell[cid].append((inc["start_ts"], inc["end_ts"]))

    planned_slots_by_cell = {
        cid: _expand_intervals_to_slot_indices(iv_list, slot_index)
        for cid, iv_list in planned_intervals_by_cell.items()
    }

    # Collect confirmed sleeping intervals from stored Stage 4 detections.
    sleeping_intervals_by_cell: dict[str, list[tuple[datetime, datetime]]] = defaultdict(list)
    for sc in db["sleeping_cells"].find({}, {"_id": 0, "cell_id": 1, "start": 1, "end": 1}):
        sleeping_intervals_by_cell[sc["cell_id"]].append((sc["start"], sc["end"]))

    sleeping_slots_by_cell = {
        cid: _expand_intervals_to_slot_indices(iv_list, slot_index)
        for cid, iv_list in sleeping_intervals_by_cell.items()
    }

    # Initialize every cell row to '0' (missing) and assign status ONLY where readings exist.
    row_buffers: dict[str, list[str]] = {
        m.cell_id: [STATUS_MISSING] * slot_count for m in ordered_cells
    }

    cursor = (
        db["readings"]
        .find({}, {"_id": 0, "cell_id": 1, "ts": 1, "avail_sec": 1})
        .sort([("cell_id", ASCENDING), ("ts", ASCENDING)])
        .batch_size(8000)
    )

    for doc in cursor:
        cid = doc["cell_id"]
        buf = row_buffers.get(cid)
        if buf is None:
            continue
        idx = slot_index.get(ensure_utc(doc["ts"]))
        if idx is None:
            continue

        # Precedence for existing reading: Planned > Down (avail_sec == 0) > Sleeping > Up
        if idx in planned_slots_by_cell.get(cid, ()):
            buf[idx] = STATUS_PLANNED
        elif doc.get("avail_sec") == 0:
            buf[idx] = STATUS_DOWN
        elif idx in sleeping_slots_by_cell.get(cid, ()):
            buf[idx] = STATUS_SLEEPING
        else:
            buf[idx] = STATUS_UP

    rows = [
        HeatmapRow(
            cell_id=m.cell_id,
            site_id=m.site_id,
            cluster=m.cluster,
            vendor=m.vendor,
            band_mhz=m.band_mhz,
            cell_status=m.status,
            decommissioned_at=to_utc_iso(m.decommissioned_at) if m.decommissioned_at else None,
            statuses="".join(row_buffers[m.cell_id]),
        )
        for m in ordered_cells
    ]

    return HeatmapResponse(
        cell_count=len(rows),
        slot_count=slot_count,
        expected_cell_count=EXPECTED_CELL_COUNT,
        expected_slot_count=EXPECTED_SLOT_COUNT,
        dimensions_valid=(len(rows) == EXPECTED_CELL_COUNT and slot_count == EXPECTED_SLOT_COUNT),
        slot_minutes=SLOT_MINUTES,
        status_legend=STATUS_LEGEND,
        status_precedence=STATUS_PRECEDENCE,
        time_axis=time_axis,
        rows=rows,
    )


def get_data_gaps(
    db: Database,
    cell_metadata: dict[str, CellMetadata],
) -> DataGapsResponse:
    """Identify site-wide missing 5-minute slots where ALL cells on a site have no reading."""
    sites = sorted({m.site_id for m in cell_metadata.values()})
    if not sites:
        return DataGapsResponse(total_gaps=0, total_missing_slots=0, label=DATA_GAP_LABEL, gaps=[])

    minmax = list(
        db["readings"].aggregate(
            [{"$group": {"_id": None, "min_ts": {"$min": "$ts"}, "max_ts": {"$max": "$ts"}}}]
        )
    )
    if not minmax or minmax[0].get("min_ts") is None:
        return DataGapsResponse(total_gaps=0, total_missing_slots=0, label=DATA_GAP_LABEL, gaps=[])

    axis_dts = build_time_axis(minmax[0]["min_ts"], minmax[0]["max_ts"], SLOT_MINUTES)
    step = timedelta(minutes=SLOT_MINUTES)

    site_present_ts: dict[str, set[datetime]] = defaultdict(set)
    for doc in db["readings"].find({}, {"_id": 0, "site_id": 1, "ts": 1}).batch_size(8000):
        site_present_ts[doc["site_id"]].add(ensure_utc(doc["ts"]))

    gaps: list[DataGapItem] = []
    total_missing_slots = 0

    for site_id in sites:
        present = site_present_ts.get(site_id, set())
        run_start: datetime | None = None
        run_last: datetime | None = None
        run_count = 0

        def _flush_gap() -> None:
            nonlocal total_missing_slots, run_start, run_last, run_count
            if run_start is not None and run_last is not None and run_count > 0:
                end_dt = run_last + step
                gaps.append(
                    DataGapItem(
                        site_id=site_id,
                        start_ts=to_utc_iso(run_start),
                        end_ts=to_utc_iso(end_dt),
                        missing_slots=run_count,
                        duration_minutes=run_count * SLOT_MINUTES,
                        label=DATA_GAP_LABEL,
                    )
                )
                total_missing_slots += run_count
            run_start = None
            run_last = None
            run_count = 0

        for slot_dt in axis_dts:
            if slot_dt not in present:
                if run_start is None:
                    run_start = slot_dt
                    run_last = slot_dt
                    run_count = 1
                elif slot_dt - run_last == step:
                    run_last = slot_dt
                    run_count += 1
                else:
                    _flush_gap()
                    run_start = slot_dt
                    run_last = slot_dt
                    run_count = 1
            else:
                _flush_gap()

        _flush_gap()

    gaps.sort(key=lambda g: (g.start_ts, g.site_id))
    return DataGapsResponse(
        total_gaps=len(gaps),
        total_missing_slots=total_missing_slots,
        label=DATA_GAP_LABEL,
        gaps=gaps,
    )


def get_analytics(
    db: Database,
    cell_metadata: dict[str, CellMetadata],
) -> AnalyticsResponse:
    """Compute genuine MongoDB-backed hourly, vendor, PRB-histogram, and cell-level analytics."""
    summary_doc = db["analytics_summary"].find_one({"_id": "kpi_summary"}) or {}
    readings_col = db["readings"]

    hourly_raw = list(
        readings_col.aggregate(
            [
                {
                    "$group": {
                        "_id": {
                            "$dateToString": {
                                "format": "%Y-%m-%dT%H:00:00Z",
                                "date": "$ts",
                            }
                        },
                        "traffic_bytes": {"$sum": {"$ifNull": ["$traffic_bytes", 0]}},
                        "prb_sum": {
                            "$sum": {
                                "$cond": [
                                    {"$ne": ["$normalized_prb", None]},
                                    "$normalized_prb",
                                    0.0,
                                ]
                            }
                        },
                        "prb_count": {
                            "$sum": {
                                "$cond": [{"$ne": ["$normalized_prb", None]}, 1, 0]
                            }
                        },
                        "reading_count": {"$sum": 1},
                        "down_slots": {
                            "$sum": {"$cond": [{"$eq": ["$avail_sec", 0]}, 1, 0]}
                        },
                    }
                },
                {"$sort": {"_id": 1}},
            ]
        )
    )

    hourly_series = [
        HourlyMetricItem(
            hour_utc=row["_id"],
            traffic_bytes=int(row["traffic_bytes"]),
            traffic_gb=round(int(row["traffic_bytes"]) / 1_000_000_000, 3),
            mean_prb=(
                round(float(row["prb_sum"]) / int(row["prb_count"]), 2)
                if int(row["prb_count"]) > 0
                else None
            ),
            reading_count=int(row["reading_count"]),
            down_slots=int(row["down_slots"]),
        )
        for row in hourly_raw
    ]

    vendor_cell_counts: dict[str, int] = defaultdict(int)
    for meta in cell_metadata.values():
        vendor_cell_counts[meta.vendor] += 1

    vendor_raw = list(
        readings_col.aggregate(
            [
                {
                    "$group": {
                        "_id": "$vendor",
                        "traffic_bytes": {"$sum": {"$ifNull": ["$traffic_bytes", 0]}},
                        "reading_count": {"$sum": 1},
                        "prb_sum": {
                            "$sum": {
                                "$cond": [
                                    {"$ne": ["$normalized_prb", None]},
                                    "$normalized_prb",
                                    0.0,
                                ]
                            }
                        },
                        "valid_prb_count": {
                            "$sum": {
                                "$cond": [{"$ne": ["$normalized_prb", None]}, 1, 0]
                            }
                        },
                    }
                },
                {"$sort": {"_id": 1}},
            ]
        )
    )

    by_vendor = [
        VendorMetricItem(
            vendor=str(row["_id"]),
            cell_count=vendor_cell_counts.get(str(row["_id"]), 0),
            reading_count=int(row["reading_count"]),
            valid_prb_count=int(row["valid_prb_count"]),
            traffic_bytes=int(row["traffic_bytes"]),
            traffic_gb=round(int(row["traffic_bytes"]) / 1_000_000_000, 2),
            mean_prb=(
                round(float(row["prb_sum"]) / int(row["valid_prb_count"]), 2)
                if int(row["valid_prb_count"]) > 0
                else None
            ),
        )
        for row in vendor_raw
    ]

    # PRB 10% histogram buckets (0-100%)
    bucket_counts = [0] * 10
    restarts_by_cell: dict[str, int] = defaultdict(int)
    prev_counter: dict[str, int] = {}
    valid_prb_count = 0
    empty_prb_count = 0
    total_restarts = 0

    cell_stats_raw = {
        row["_id"]: row
        for row in readings_col.aggregate(
            [
                {
                    "$group": {
                        "_id": "$cell_id",
                        "site_id": {"$first": "$site_id"},
                        "vendor": {"$first": "$vendor"},
                        "band_mhz": {"$first": "$band_mhz"},
                        "traffic_bytes": {"$sum": {"$ifNull": ["$traffic_bytes", 0]}},
                        "reading_count": {"$sum": 1},
                        "prb_sum": {
                            "$sum": {
                                "$cond": [
                                    {"$ne": ["$normalized_prb", None]},
                                    "$normalized_prb",
                                    0.0,
                                ]
                            }
                        },
                        "valid_prb_count": {
                            "$sum": {
                                "$cond": [{"$ne": ["$normalized_prb", None]}, 1, 0]
                            }
                        },
                        "empty_prb_count": {
                            "$sum": {
                                "$cond": [{"$eq": ["$normalized_prb", None]}, 1, 0]
                            }
                        },
                        "down_slots": {
                            "$sum": {"$cond": [{"$eq": ["$avail_sec", 0]}, 1, 0]}
                        },
                    }
                }
            ]
        )
    }

    for doc in (
        readings_col.find(
            {},
            {"_id": 0, "cell_id": 1, "dl_bytes_total": 1, "normalized_prb": 1},
        )
        .sort([("cell_id", ASCENDING), ("ts", ASCENDING)])
        .batch_size(8000)
    ):
        cid = doc["cell_id"]
        counter_val = doc.get("dl_bytes_total")
        if counter_val is not None:
            counter = int(counter_val)
            prev = prev_counter.get(cid)
            if prev is not None and counter < prev:
                restarts_by_cell[cid] += 1
                total_restarts += 1
            prev_counter[cid] = counter

        prb = doc.get("normalized_prb")
        if prb is None:
            empty_prb_count += 1
        else:
            valid_prb_count += 1
            idx = min(9, max(0, int(float(prb) // 10)))
            bucket_counts[idx] += 1

    prb_histogram = [
        PrbBucketItem(
            label=f"{i * 10}–{(i + 1) * 10}%",
            min_pct=i * 10,
            max_pct=(i + 1) * 10,
            count=bucket_counts[i],
        )
        for i in range(10)
    ]

    cells_out: list[CellAnalyticsItem] = []
    for cid, row in cell_stats_raw.items():
        v_count = int(row["valid_prb_count"])
        t_bytes = int(row["traffic_bytes"])
        cells_out.append(
            CellAnalyticsItem(
                cell_id=cid,
                site_id=str(row["site_id"]),
                vendor=str(row["vendor"]),
                band_mhz=int(row["band_mhz"]),
                traffic_bytes=t_bytes,
                traffic_gb=round(t_bytes / 1_000_000_000, 3),
                mean_prb=round(float(row["prb_sum"]) / v_count, 2) if v_count > 0 else None,
                reading_count=int(row["reading_count"]),
                empty_prb_count=int(row["empty_prb_count"]),
                down_slots=int(row["down_slots"]),
                counter_restarts=restarts_by_cell.get(cid, 0),
            )
        )

    cells_out.sort(key=lambda c: (-c.traffic_bytes, c.cell_id))
    top_restart_cells = sorted(
        [c for c in cells_out if c.counter_restarts > 0],
        key=lambda c: (-c.counter_restarts, -c.traffic_bytes, c.cell_id),
    )[:15]

    total_readings = sum(c.reading_count for c in cells_out)
    total_bytes = sum(c.traffic_bytes for c in cells_out)
    mean_prb = float(summary_doc.get("mean_prb", 0.0))
    if not summary_doc and valid_prb_count > 0:
        prb_total_sum = sum(float(r["prb_sum"]) for r in cell_stats_raw.values())
        mean_prb = round(prb_total_sum / valid_prb_count, 2)

    slot_span = len(hourly_series) * 12 if hourly_series else 0
    expected_capacity = len(cell_metadata) * max(slot_span, EXPECTED_SLOT_COUNT if total_readings > 0 else 0)

    return AnalyticsResponse(
        total_traffic_gb=float(summary_doc.get("total_traffic_gb", round(total_bytes / 1_000_000_000, 2))),
        mean_prb=mean_prb,
        clean_readings=int(summary_doc.get("readings_processed", total_readings)),
        valid_prb_count=valid_prb_count,
        empty_prb_count=empty_prb_count,
        counter_restarts=int(summary_doc.get("counter_restarts", total_restarts)),
        expected_slot_capacity=expected_capacity,
        hourly_series=hourly_series,
        by_vendor=by_vendor,
        prb_histogram=prb_histogram,
        top_restart_cells=top_restart_cells,
        cells=cells_out,
    )


def get_workers(
    db: Database,
    settings: Settings,
    cell_metadata: dict[str, CellMetadata],
) -> WorkersResponse:
    """Return configured worker site assignments, stored reading counts, and recorded run telemetry if present."""
    num_workers = settings.workers
    sites = sorted({m.site_id for m in cell_metadata.values()})

    # Exact stored reading counts per site from MongoDB
    stored_by_site = {
        str(row["_id"]): int(row["stored_rows"])
        for row in db["readings"].aggregate(
            [{"$group": {"_id": "$site_id", "stored_rows": {"$sum": 1}}}]
        )
    }

    sites_by_worker: dict[int, list[str]] = {i: [] for i in range(num_workers)}
    for site_id in sites:
        w_idx = route_site_to_worker(site_id, num_workers)
        sites_by_worker[w_idx].append(site_id)

    run_doc = db["worker_runs"].find_one({"_id": "latest_run"})
    telemetry_by_idx: dict[int, dict] = {}
    has_matching_telemetry = False
    if run_doc and int(run_doc.get("workers_count", -1)) == num_workers:
        has_matching_telemetry = True
        for w_entry in run_doc.get("workers", []):
            telemetry_by_idx[int(w_entry["worker_id"])] = w_entry

    workers_out: list[WorkerItem] = []
    for idx in range(num_workers):
        assigned = sites_by_worker[idx]
        site_items = [
            WorkerSiteItem(
                site_id=sid,
                stored_clean_readings=stored_by_site.get(sid, 0),
            )
            for sid in assigned
        ]
        stored_total = sum(s.stored_clean_readings for s in site_items)
        tel = telemetry_by_idx.get(idx) if has_matching_telemetry else None

        if tel is not None:
            raw_err = tel.get("errors")
            err_text = None if raw_err in (None, "", 0) else str(raw_err)
            workers_out.append(
                WorkerItem(
                    worker_number=idx + 1,
                    worker_index=idx,
                    assigned_site_count=len(assigned),
                    assigned_sites=site_items,
                    stored_clean_readings=stored_total,
                    telemetry_recorded=True,
                    rows_processed=tel.get("raw_received"),
                    batches_processed=tel.get("batches_processed"),
                    duplicates_resolved=tel.get("duplicates_resolved"),
                    finalized_written=tel.get("finalized_written"),
                    duration_seconds=tel.get("duration_seconds"),
                    throughput_rows_per_sec=tel.get("throughput_rows_per_sec"),
                    status=str(tel.get("status", "Completed")),
                    errors=err_text,
                )
            )
        else:
            workers_out.append(
                WorkerItem(
                    worker_number=idx + 1,
                    worker_index=idx,
                    assigned_site_count=len(assigned),
                    assigned_sites=site_items,
                    stored_clean_readings=stored_total,
                    telemetry_recorded=False,
                    rows_processed=None,
                    batches_processed=None,
                    duplicates_resolved=None,
                    finalized_written=None,
                    duration_seconds=None,
                    throughput_rows_per_sec=None,
                    status="Not recorded",
                    errors=None,
                )
            )

    return WorkersResponse(
        configured_workers=num_workers,
        routing_strategy="CRC32(site_id) % workers",
        total_sites=len(sites),
        telemetry_recorded=has_matching_telemetry,
        last_run_source=(
            "Persisted worker_runs telemetry"
            if has_matching_telemetry
            else "Static routing + MongoDB stored readings (per-worker execution telemetry not recorded)"
        ),
        last_run_at_utc=(
            to_utc_iso(run_doc["recorded_at_utc"])
            if has_matching_telemetry and run_doc.get("recorded_at_utc")
            else None
        ),
        total_duration_seconds=(
            run_doc.get("total_duration_seconds") if has_matching_telemetry else None
        ),
        workers=workers_out,
    )
