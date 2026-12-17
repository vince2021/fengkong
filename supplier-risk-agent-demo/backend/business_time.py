"""UTC output for system-owned UTC database columns (including SQLite round trips).

Do not use this to guess the timezone of legacy JSON timeline strings or user input.
SQLite strips tzinfo from DateTime(timezone=True); its CURRENT_TIMESTAMP is UTC.
"""
from datetime import datetime, timezone


def utc_storage_timestamp(value: datetime | None) -> str | None:
    if value is None:
        return None
    return (value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)).isoformat()
