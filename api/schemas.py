"""Pydantic response schemas for Stage 5 read-only FastAPI endpoints."""

from pydantic import BaseModel


class SummaryResponse(BaseModel):
    """Stored pipeline summary metrics from MongoDB analytics_summary."""

    clean_readings: int
    total_traffic_bytes: int
    total_traffic_gb: float
    unplanned_incidents: int
    planned_incidents: int
    total_site_incidents: int
    cell_incidents_count: int
    mean_prb: float
    prb_readings_included: int
    counter_restarts: int
    sleeping_cells_count: int
    sleeping_windows_count: int
    near_miss_windows_count: int
    decommissioned_cells_count: int
    sleeping_cell_ids: list[str]
    dataset_start_utc: str | None = None
    dataset_end_utc: str | None = None
    last_updated_utc: str | None = None


class CellIncidentRef(BaseModel):
    """Individual cell outage contributing to a merged site incident."""

    cell_id: str
    start_ts: str
    end_ts: str
    duration_minutes: int
    slot_count: int


class IncidentItem(BaseModel):
    """Site-level incident returned by GET /api/incidents."""

    incident_id: str
    site_id: str
    affected_cells: list[str]
    start_ts: str
    end_ts: str
    duration_minutes: int
    classification: str
    maintenance_ticket: str | None = None
    reason: str
    cell_incidents: list[CellIncidentRef]


class IncidentsResponse(BaseModel):
    """Response envelope for GET /api/incidents."""

    total_count: int
    unplanned_count: int
    planned_count: int
    incidents: list[IncidentItem]


class SleepingWindowItem(BaseModel):
    """Single contiguous sleeping-cell detection window."""

    window_id: str
    start: str
    end: str
    duration_minutes: int
    consecutive_slots: int
    day1_traffic_bytes: int
    day2_traffic_bytes: int
    traffic_ratio: float
    reason: str


class PeerCellEvidenceItem(BaseModel):
    """Aggregated traffic evidence for one same-site peer cell."""

    cell_id: str
    valid_slots: int
    total_traffic_bytes: int
    avg_traffic_bytes: float
    is_active: bool


class SleepingCellItem(BaseModel):
    """Merged cell-level sleeping-cell diagnostics across all stored windows."""

    cell_id: str
    site_id: str
    first_start: str
    last_end: str
    total_sleeping_minutes: int
    total_sleeping_slots: int
    window_count: int
    windows: list[SleepingWindowItem]
    day1_traffic_bytes: int
    day2_traffic_bytes: int
    day1_average_traffic_bytes: float
    day2_average_traffic_bytes: float
    traffic_ratio: float
    rrc_conn_day1_total: int
    rrc_conn_day2_total: int
    rrc_conn_day1_avg: float
    rrc_conn_day2_avg: float
    call_attempts_day1_total: int
    call_attempts_day2_total: int
    call_attempts_day1_avg: float
    call_attempts_day2_avg: float
    peer_total_count: int
    peer_active_count: int
    peer_active_ratio: float
    peers: list[PeerCellEvidenceItem]
    is_decommissioned: bool
    reason: str


class SleepingCellsResponse(BaseModel):
    """Response envelope for GET /api/sleeping-cells."""

    cell_count: int
    window_count: int
    cells: list[SleepingCellItem]


class HeatmapRow(BaseModel):
    """Compact row representation for one cell across all time slots."""

    cell_id: str
    site_id: str
    cluster: str
    vendor: str
    band_mhz: int
    cell_status: str
    decommissioned_at: str | None = None
    statuses: str


class HeatmapResponse(BaseModel):
    """Full network matrix payload for GET /api/heatmap."""

    cell_count: int
    slot_count: int
    expected_cell_count: int
    expected_slot_count: int
    dimensions_valid: bool
    slot_minutes: int
    status_legend: dict[str, str]
    status_precedence: list[str]
    time_axis: list[str]
    rows: list[HeatmapRow]


class DataGapItem(BaseModel):
    """Site-wide missing telemetry interval returned by GET /api/data-gaps."""

    site_id: str
    start_ts: str
    end_ts: str
    missing_slots: int
    duration_minutes: int
    label: str


class DataGapsResponse(BaseModel):
    """Response envelope for GET /api/data-gaps."""

    total_gaps: int
    total_missing_slots: int
    label: str
    gaps: list[DataGapItem]


class HourlyMetricItem(BaseModel):
    """Hourly aggregated traffic and PRB metrics."""

    hour_utc: str
    traffic_gb: float
    traffic_bytes: int
    mean_prb: float | None = None
    reading_count: int
    down_slots: int


class VendorMetricItem(BaseModel):
    """Per-vendor traffic, PRB, and cell breakdown."""

    vendor: str
    cell_count: int
    reading_count: int
    valid_prb_count: int
    traffic_gb: float
    traffic_bytes: int
    mean_prb: float | None = None


class PrbBucketItem(BaseModel):
    """PRB utilization histogram bucket."""

    label: str
    min_pct: int
    max_pct: int
    count: int


class CellAnalyticsItem(BaseModel):
    """Per-cell traffic, PRB, availability, and restart summary."""

    cell_id: str
    site_id: str
    vendor: str
    band_mhz: int
    traffic_gb: float
    traffic_bytes: int
    mean_prb: float | None = None
    reading_count: int
    empty_prb_count: int
    down_slots: int
    counter_restarts: int


class AnalyticsResponse(BaseModel):
    """Detailed MongoDB-backed analytics payload for Overview charts and Analytics page."""

    total_traffic_gb: float
    mean_prb: float
    clean_readings: int
    valid_prb_count: int
    empty_prb_count: int
    counter_restarts: int
    expected_slot_capacity: int
    hourly_series: list[HourlyMetricItem]
    by_vendor: list[VendorMetricItem]
    prb_histogram: list[PrbBucketItem]
    top_restart_cells: list[CellAnalyticsItem]
    cells: list[CellAnalyticsItem]


class WorkerSiteItem(BaseModel):
    """One site routed to a worker with its stored MongoDB reading count."""

    site_id: str
    stored_clean_readings: int


class WorkerItem(BaseModel):
    """Per-worker assignment and recorded execution telemetry (or explicit Not recorded)."""

    worker_number: int
    worker_index: int
    assigned_site_count: int
    assigned_sites: list[WorkerSiteItem]
    stored_clean_readings: int
    telemetry_recorded: bool
    rows_processed: int | None = None
    batches_processed: int | None = None
    duplicates_resolved: int | None = None
    finalized_written: int | None = None
    duration_seconds: float | None = None
    throughput_rows_per_sec: float | None = None
    status: str
    errors: str | None = None


class WorkersResponse(BaseModel):
    """Response envelope for GET /api/workers."""

    configured_workers: int
    routing_strategy: str
    total_sites: int
    telemetry_recorded: bool
    last_run_source: str
    last_run_at_utc: str | None = None
    total_duration_seconds: float | None = None
    workers: list[WorkerItem]
