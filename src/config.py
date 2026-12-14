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
    cells_csv_path: str = Field(default="cells.csv")
    maintenance_csv_path: str = Field(default="maintenance.csv")
    log_level: str = Field(default="INFO")


def get_settings() -> Settings:
    """Return a freshly loaded Settings instance."""
    return Settings()
