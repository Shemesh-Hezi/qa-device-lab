"""One place for "now". Tests can monkeypatch `utcnow` to freeze time.

All datetimes in the DB are naive UTC (SQLite has no time zones).
"""
from datetime import UTC, datetime


def utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None, microsecond=0)


def to_utc_naive(value: datetime) -> datetime:
    """Convert an incoming datetime to naive UTC. A naive input is assumed to be UTC."""
    if value.tzinfo is not None:
        value = value.astimezone(UTC).replace(tzinfo=None)
    return value.replace(microsecond=0)
