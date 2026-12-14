"""FastAPI routes and dependency providers for Stage 5 read-only endpoints."""

from collections.abc import Generator
from functools import lru_cache

from fastapi import APIRouter, Depends, HTTPException, status
from pymongo.database import Database
from pymongo.errors import PyMongoError

from api.schemas import (
    AnalyticsResponse,
    DataGapsResponse,
    HeatmapResponse,
    IncidentsResponse,
    SleepingCellsResponse,
    SummaryResponse,
    WorkersResponse,
)
from api.services import (
    SummaryNotFoundError,
    get_analytics,
    get_data_gaps,
    get_heatmap,
    get_incidents,
    get_sleeping_cells,
    get_summary,
    get_workers,
)
from src.config import Settings, get_settings
from src.metadata import load_cell_metadata
from src.models import CellMetadata
from src.storage import get_mongo_client

router = APIRouter(prefix="/api", tags=["kpi-console"])


def get_db() -> Generator[Database, None, None]:
    """Yield a MongoDB database handle configured from application Settings."""
    settings = get_settings()
    client = get_mongo_client(settings.mongo_uri)
    try:
        yield client[settings.mongo_db_name]
    finally:
        client.close()


@lru_cache(maxsize=1)
def _cached_cell_metadata(cells_csv_path: str) -> dict[str, CellMetadata]:
    return load_cell_metadata(cells_csv_path)


def get_cell_meta() -> dict[str, CellMetadata]:
    """Provide static cell/site metadata loaded from cells.csv."""
    settings = get_settings()
    return _cached_cell_metadata(settings.cells_csv_path)


@router.get("/summary", response_model=SummaryResponse)
def read_summary(db: Database = Depends(get_db)) -> SummaryResponse:
    """Return stored Stage 1-4 summary metrics from analytics_summary."""
    try:
        return get_summary(db)
    except SummaryNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except PyMongoError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Database unavailable while reading summary: {exc}",
        ) from exc


@router.get("/incidents", response_model=IncidentsResponse)
def read_incidents(db: Database = Depends(get_db)) -> IncidentsResponse:
    """Return stored site incidents sorted unplanned-first then by start time."""
    try:
        return get_incidents(db)
    except PyMongoError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Database unavailable while reading incidents: {exc}",
        ) from exc


@router.get("/sleeping-cells", response_model=SleepingCellsResponse)
def read_sleeping_cells(db: Database = Depends(get_db)) -> SleepingCellsResponse:
    """Return merged cell-level sleeping-cell detections from sleeping_cells."""
    try:
        return get_sleeping_cells(db)
    except PyMongoError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Database unavailable while reading sleeping cells: {exc}",
        ) from exc


@router.get("/heatmap", response_model=HeatmapResponse)
def read_heatmap(
    db: Database = Depends(get_db),
    cell_meta: dict[str, CellMetadata] = Depends(get_cell_meta),
) -> HeatmapResponse:
    """Return compact 480x576 network status matrix."""
    try:
        return get_heatmap(db, cell_meta)
    except PyMongoError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Database unavailable while building heatmap: {exc}",
        ) from exc


@router.get("/data-gaps", response_model=DataGapsResponse)
def read_data_gaps(
    db: Database = Depends(get_db),
    cell_meta: dict[str, CellMetadata] = Depends(get_cell_meta),
) -> DataGapsResponse:
    """Return site-wide missing telemetry intervals (never classified as outages)."""
    try:
        return get_data_gaps(db, cell_meta)
    except PyMongoError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Database unavailable while detecting data gaps: {exc}",
        ) from exc


@router.get("/analytics", response_model=AnalyticsResponse)
def read_analytics(
    db: Database = Depends(get_db),
    cell_meta: dict[str, CellMetadata] = Depends(get_cell_meta),
) -> AnalyticsResponse:
    """Return MongoDB-backed hourly, vendor, PRB distribution, and cell-level analytics."""
    try:
        return get_analytics(db, cell_meta)
    except PyMongoError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Database unavailable while computing analytics: {exc}",
        ) from exc


@router.get("/workers", response_model=WorkersResponse)
def read_workers(
    db: Database = Depends(get_db),
    cell_meta: dict[str, CellMetadata] = Depends(get_cell_meta),
    settings: Settings = Depends(get_settings),
) -> WorkersResponse:
    """Return deterministic site-to-worker assignments, stored counts, and recorded run telemetry if present."""
    try:
        return get_workers(db, settings, cell_meta)
    except PyMongoError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Database unavailable while reading workers: {exc}",
        ) from exc
