"""NSE cash market calendar: trading hours and exchange holidays, with no API calls.

Holidays come from app/data/nse_holidays.json (the NSE equity-segment circular, one block per year; the UI has a
copy in frontend/src/nse-holidays.json, kept equal by a test). Add the next year's list when NSE publishes it,
usually in December. For a year with no list, only weekends and hours are known, and `known_year` says so.
"""
from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache
from pathlib import Path

IST = timezone(timedelta(hours=5, minutes=30))
PRE_OPEN, OPEN, CLOSE = time(9, 0), time(9, 15), time(15, 30)


@lru_cache
def _years() -> dict[str, dict[str, str]]:
    return json.loads((Path(__file__).parent / "data" / "nse_holidays.json").read_text())["years"]


def known_year(year: int) -> bool:
    return str(year) in _years()


def holiday(d: date) -> str | None:
    """The holiday's name when NSE is closed on that weekday, else None."""
    return _years().get(str(d.year), {}).get(d.isoformat())


def is_trading_day(d: date) -> bool:
    return d.weekday() < 5 and holiday(d) is None


def is_open(now: datetime) -> bool:
    """Normal session 9:15-15:30 IST on a trading day."""
    t = now.astimezone(IST)
    return is_trading_day(t.date()) and OPEN <= t.time() < CLOSE
