"""Time source of the todo service.

HIH:
    intent: The only place where the current time is created.
    adr: ADR-0002 Times are always in UTC internally
"""

from datetime import UTC, datetime


def utc_now() -> datetime:
    """Current time.

    HIH:
        intent: Returns the current time, always with time zone UTC.
        adr: ADR-0002
        invariant: The result always has tzinfo=UTC.
    """
    return datetime.now(UTC)


def as_utc(value: datetime) -> datetime:
    """Normalizes a point in time.

    HIH:
        intent: Converts points in time to UTC; values without a time zone count as UTC (answer to M-2 in HIH-119ha0).
        adr: ADR-0002
    """
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)
