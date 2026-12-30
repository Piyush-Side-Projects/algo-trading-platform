"""The day price: what to pay for a stock that passes everything else, set fresh every evening for the next session.

A limit buy at the last close less three quarters of an average day's move, for that day only. If it isn't filled by 3:10 PM, buy near
the close. So every buy is made on its day: no call is lost to a price that never came.

What was tested (121,994 days of strong stocks, the setup's own exits, 0.45% charges): 200 ways to set a day's price, each one always
ending in a buy, picked on 2021-23 and checked on 2024-26. In the check years this one paid 0.25% less than the open (less in each of
the six years) and made 0.33 points more a trade. The limit is reached on about one day in five; most of the gain is from buying near
the close and not at the open. Waiting up to 20 sessions for a lower price, the rule before this one, saved nothing overall: the
stocks that never came back cost as much as the others saved."""
from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import date, time

from app.calls.breakout import next_session
from app.cloud.store import Store, strip_keys
from app.core.models import Candle
from app.growth import book
from app.picks.company import STATE

CUT = 0.75  # of an average day's move
DAYS = 14
CLOSING = time(15, 10)  # from here on a buy that isn't filled is made near the close
TICKS = ((250, 0.01), (1_000, 0.05), (5_000, 0.10), (10_000, 0.50), (20_000, 1.0), (math.inf, 5.0))  # NSE's price steps, since April 2025
WAITS = "WAITS"  # the 20-session orders of the rule before this one


def move(candles: Sequence[Candle]) -> float | None:
    """An average day's move of the last 14, as a part of the last close."""
    if len(candles) <= DAYS:
        return None
    c = candles[-DAYS - 1:]
    return round(sum(max(b.high, a.close) - min(b.low, a.close) for a, b in zip(c, c[1:])) / DAYS / c[-1].close, 6)


def ask(close: float, day_move: float) -> float:
    """Rounded down to a price NSE takes."""
    price = close * (1 - CUT * day_move)
    tick = next(t for top, t in TICKS if price <= top)
    return round(math.floor(price / tick + 1e-6) * tick, 2)


def verdict(row: dict) -> dict | None:
    """{"price", "session"} for a stock that passes. None when the scan behind the row didn't measure its move."""
    day_move = row["pick"].get("move") or (row["pick"].get("pace") or {}).get("move")  # `pace`: a scan from before the day price
    if not day_move:
        return None
    return {"kind": "limit", "price": ask(row["close"], day_move), "session": next_session(date.fromisoformat(row["day"])).isoformat()}


def end_waits(store: Store) -> dict[str, dict]:
    """The 20-session orders that may still stand on Kite, once: they are forgotten here."""
    if waiting := strip_keys(store.get(STATE, WAITS) or {}).get("waits") or {}:
        book.save(store, STATE, WAITS, {"waits": {}})
    return waiting
