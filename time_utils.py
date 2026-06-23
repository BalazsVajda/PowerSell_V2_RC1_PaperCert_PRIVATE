from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

BUDAPEST_TZ = ZoneInfo("Europe/Budapest")


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def now_budapest() -> datetime:
    return datetime.now(BUDAPEST_TZ)


def ts_budapest() -> str:
    return now_budapest().strftime("%Y-%m-%d %H:%M:%S")


def today_budapest() -> str:
    return now_budapest().strftime("%Y-%m-%d")


def iso_utc() -> str:
    return now_utc().isoformat(timespec="seconds")
