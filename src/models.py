"""Data models and parsing helpers for KPI readings and cell metadata."""

from dataclasses import dataclass
from datetime import datetime, timezone


def parse_utc_timestamp(value: str) -> datetime:
    """Parse an ISO-8601 UTC timestamp string into a timezone-aware UTC datetime."""
    cleaned = value.strip()
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    dt = datetime.fromisoformat(cleaned)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def parse_optional_float(value: str) -> float | None:
    """Parse a float string, returning None when the field is empty."""
    stripped = value.strip()
    if stripped == "":
        return None
    return float(stripped)


@dataclass(frozen=True, slots=True)
class CellMetadata:
    """Static metadata for one mobile network cell from cells.csv."""

    cell_id: str
    site_id: str
    cluster: str
    vendor: str
    band_mhz: int
    status: str
    decommissioned_at: datetime | None


@dataclass(slots=True)
class CleanReading:
    """Cleaned 5-minute KPI reading ready for slot buffering and MongoDB storage."""

    ingest_seq: int
    ts: datetime
    cell_id: str
    site_id: str
    cluster: str
    vendor: str
    band_mhz: int
    dl_bytes_total: int
    prb_util_raw: float | None
    rrc_conn: int
    drop_calls: int
    call_attempts: int
    avail_sec: int

    def to_mongo_doc(self) -> dict:
        """Convert reading into a MongoDB-ready dictionary."""
        return {
            "cell_id": self.cell_id,
            "site_id": self.site_id,
            "cluster": self.cluster,
            "vendor": self.vendor,
            "band_mhz": self.band_mhz,
            "ts": self.ts,
            "ingest_seq": self.ingest_seq,
            "dl_bytes_total": self.dl_bytes_total,
            "prb_util_raw": self.prb_util_raw,
            "rrc_conn": self.rrc_conn,
            "drop_calls": self.drop_calls,
            "call_attempts": self.call_attempts,
            "avail_sec": self.avail_sec,
        }
