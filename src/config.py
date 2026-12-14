"""Application configuration loaded from environment variables or defaults."""

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for the KPI analytics pipeline."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    mongo_uri: str = Field(default="mongodb://localhost:27017")
    mongo_db_name: str = Field(default="digiplus_kpi")
    workers: int = Field(default=4, ge=1)
    batch_size: int = Field(default=1000, ge=1)
    queue_maxsize: int = Field(default=16, ge=1)
    watermark_seconds: int = Field(default=7200, ge=0)
    kpi_csv_path: str = Field(default="kpi_5min.csv")
    late_kpi_csv_path: str = Field(default="kpi_late.csv")
    cells_csv_path: str = Field(default="cells.csv")
    maintenance_csv_path: str = Field(default="maintenance.csv")
    log_level: str = Field(default="INFO")

    # Stage 3 / Change Request A7: Incident minimum consecutive down slots
    incident_min_consecutive_slots: int = Field(default=3, ge=1)

    # Stage 4: Sleeping-cell detection thresholds and rules
    # Duration of one KPI slot in minutes (shared 5-minute slot width).
    sleeping_slot_minutes: int = Field(default=5, ge=1)
    # Day 2 slot traffic must be strictly below this fraction of Day 1 traffic (default 5%).
    sleeping_traffic_ratio_threshold: float = Field(default=0.05, gt=0.0, lt=1.0)
    # Minimum valid 5-minute Day 1 traffic (bytes) required to classify Day 1 as clearly busy.
    sleeping_min_day1_busy_traffic_bytes: int = Field(default=50_000_000, ge=1)
    # Minimum consecutive qualifying Day 2 slots (6 slots = 30 minutes).
    sleeping_min_consecutive_slots: int = Field(default=6, ge=1)
    # Minimum consecutive busy-baseline slots grouped into a reported near-miss window.
    sleeping_min_near_miss_slots: int = Field(default=2, ge=1)
    # Minimum average valid 5-minute traffic (bytes) for a peer cell to be considered active.
    sleeping_peer_min_avg_traffic_bytes: int = Field(default=25_000_000, ge=1)
    # Minimum number of active same-site peer cells required during the candidate window.
    sleeping_min_active_peers: int = Field(default=1, ge=1)
    # Minimum proportion of non-self same-site peers that must be active (0.5 = at least half).
    sleeping_min_active_peer_ratio: float = Field(default=0.5, gt=0.0, le=1.0)


def get_settings() -> Settings:
    """Return a freshly loaded Settings instance."""
    return Settings()
