"""Splits and bonuses taken out of stored prices, so that one never looks like a fall.

Upstox usually sends prices that are already adjusted, but not for every stock (VRL Logistics' bonus of August 2025 was missing), and
NSE's daily files never are. NSE's daily report names each split and bonus on the day it starts to count: splits.csv has those from
November 2022 to 24 Dec 2026, the evening job adds the later ones. Demergers are left alone: NSE gives no ratio for them."""
from __future__ import annotations

import csv
import logging
import math
from collections.abc import Callable, Sequence
from datetime import date, timedelta
from functools import cache
from pathlib import Path

from app.backtest.store import BundleStore
from app.cloud.candles import merge_candles
from app.core.models import Candle
from app.data.nse_eod import IST, DayReport, NotPublished, NseError

log = logging.getLogger(__name__)
BUNDLE = "splits"  # {"read": the last day looked at, "events": symbol -> [[day, factor, gap]]} (nse_eod.parse_splits)
FILE_TO = date(2026, 12, 24)
BACK = 45  # days a late run looks back
CLEAR = 0.78  # a factor under this is a gap no trading day makes, as prices may move 20% at most
NEAR = 10  # days: a stock that didn't trade around the split
Event = tuple[str, float, float]  # day, factor, gap


@cache
def _file() -> dict[str, list[Event]]:
    out: dict[str, list[Event]] = {}
    with (Path(__file__).parent / "splits.csv").open() as f:
        for r in csv.DictReader(f):
            out.setdefault(r["symbol"], []).append((r["date"], float(r["factor"]), float(r["gap"])))
    return out


def load(bundles: BundleStore) -> dict[str, list[Event]]:
    """Symbol -> its splits and bonuses, oldest first."""
    out = {s: list(e) for s, e in _file().items()}
    for sym, more in ((bundles.load(BUNDLE) or {}).get("events") or {}).items():
        have = {d for d, _, _ in out.get(sym, [])}
        out[sym] = sorted([*out.get(sym, []), *((d, f, g) for d, f, g in more if d not in have)])
    return out


def update(bundles: BundleStore, today: date, report: Callable[[date], DayReport]) -> str:
    """Read the daily reports since the last run. A day that fails is read again, and the ones after it, by the next run."""
    old = bundles.load(BUNDLE, fresh=True) or {}
    events, read, said = dict(old.get("events") or {}), date.fromisoformat(old.get("read") or FILE_TO.isoformat()), "ok"
    day = max(read, today - timedelta(days=BACK))
    while day < today:
        day += timedelta(days=1)
        if day.weekday() < 5:
            try:
                for sym, (factor, gap) in report(day).splits.items():
                    events[sym] = [e for e in events.get(sym, []) if e[0] != day.isoformat()] + [[day.isoformat(), factor, gap]]
            except NotPublished:
                if day == today:  # a holiday, or not out yet: look again
                    break
            except (NseError, OSError) as e:
                said = f"not read: {e}"
                break
        read = day
    bundles.save(BUNDLE, {"read": read.isoformat(), "events": events})
    return said


def since(events: Sequence[Event], day: date) -> float:
    """What the splits and bonuses after `day` multiply a price of that day by."""
    return math.prod(f for d, f, _ in events if d > day.isoformat())


def _day(c: Candle) -> str:
    return c.ts.astimezone(IST).date().isoformat()


def _times(c: Candle, factor: float) -> Candle:
    price = lambda x: round(x * factor, 2)
    return c.model_copy(update={"open": price(c.open), "high": price(c.high), "low": price(c.low), "close": price(c.close), "volume": round(c.volume / factor)})


def unadjusted(candles: Sequence[Candle], events: Sequence[Event]) -> list[Candle]:
    """Prices as they were traded (NSE's daily files), each multiplied by every split after it."""
    out = []
    for c in candles:
        factor = math.prod(f for d, f, _ in events if d > _day(c))
        out.append(_times(c, factor) if factor != 1 else c)
    return out


def fix(candles: list[Candle], events: Sequence[Event]) -> list[Candle]:
    """A series that may or may not be adjusted (Upstox, or stored earlier). The very same list when there is nothing to do."""
    if not events or not candles:
        return candles
    days, out = [_day(c) for c in candles], candles
    gap_at = lambda i: math.log(out[i].open / out[i - 1].close)
    for day, factor, gap in events:
        i = next((i for i, d in enumerate(days) if d >= day), None)
        if not i or (date.fromisoformat(days[i]) - date.fromisoformat(days[i - 1])).days > 2 * NEAR or (date.fromisoformat(days[i]) - date.fromisoformat(day)).days > NEAR:
            continue
        if abs(gap_at(i) - math.log(gap)) >= abs(gap_at(i) - math.log(gap / factor)):
            # adjusted on the day itself, but maybe only from a few days before it: new bars were once put behind old ones as they came
            i = next((j for j in range(i - 1, 0, -1) if factor < CLEAR and (date.fromisoformat(day) - date.fromisoformat(days[j])).days <= NEAR
                      and abs(gap_at(j) - math.log(factor)) < 0.06), None)
        if i:
            out = [*(_times(c, factor) for c in out[:i]), *out[i:]]
    return out


def join(stored: list[Candle], new: list[Candle], events: Sequence[Event]) -> list[Candle]:
    """`new` bars merged into the stored ones. After a split the new ones can come adjusted while the stored ones aren't: seen on a bar
    both have."""
    if events and stored and new:
        new, have = fix(new, events), {c.ts: c for c in stored}
        if both := next((c for c in new if c.ts in have), None):
            factor = math.prod(f for d, f, _ in events if d > _day(both))
            seen = math.log(both.close / have[both.ts].close)
            if factor != 1 and abs(seen - math.log(factor)) < abs(seen):
                stored = [_times(c, factor) for c in stored]
    return merge_candles(stored, new)
