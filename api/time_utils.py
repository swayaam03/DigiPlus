"""UTC and IST (Asia/Kolkata) timestamp formatting and 5-minute slot axis helpers."""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

IST_ZONE = ZoneInfo("Asia/Kolkata")
SLOT_DURATION = timedelta(minutes=5)


def ensure_utc(dt: datetime) -> datetime:
    """Normalize naive or aware datetimes to timezone-aware UTC."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def to_utc_iso(dt: datetime) -> str:
    """Format a datetime as an ISO-8601 UTC string ending in 'Z'."""
    return ensure_utc(dt).strftime("%Y-%m-%dT%H:%M:%SZ")


def to_ist_iso(dt: datetime) -> str:
    """Format a datetime as an ISO-8601 Asia/Kolkata (+05:30) string."""
    return ensure_utc(dt).astimezone(IST_ZONE).isoformat()


def build_time_axis(
    min_ts: datetime,
    max_ts: datetime,
    slot_minutes: int = 5,
) -> list[datetime]:
    """Generate an ordered list of UTC slot timestamps from min_ts through max_ts inclusive."""
    start = ensure_utc(min_ts)
    end = ensure_utc(max_ts)
    step = timedelta(minutes=slot_minutes)
    axis: list[datetime] = []
    cur = start
    while cur <= end:
        axis.append(cur)
        cur += step
    return axis
