"""Buy now, or ask a lower price first? Read once a stock passes everything else.

Six signs say a price ran too fast. With up to two it is calm: buy at the next open. With three or more it is stretched: ask one
average day's move less for 20 sessions, and if that price never comes, buy at the open after them. A stock is never skipped because
the lower price didn't come.

What was tested (33,529 readings of strong stocks from May 2023 to November 2026, the setup's own exits, 0.45% charges): waiting made
a calm stock's price no better, and a stretched one's about 1% better; the lower price came in 71% of the cases. Skipping what didn't
come cost most (6.8% a signal against 9.5%). It held in 2024 to 2026, not in 2023. The signs were picked after seeing all years, and
the gain in the final profit is too small to be sure of."""
from __future__ import annotations

from collections.abc import Sequence
from datetime import date

from app.backtest.signals import ist_day
from app.calls.breakout import next_session
from app.cloud.store import Store, strip_keys
from app.core.models import Candle
from app.data import splits
from app.growth import book
from app.picks.company import STATE

OVER, RSI, FIVE, TWENTY, MOVE, VOLUME = 0.15, 70, 0.10, 0.20, 0.045, 2.0
STRETCHED = 3  # signs, of 6
WAIT = 20  # sessions
YEAR, AVERAGE, DAYS, USUAL = 250, 50, 14, 20
WAITS = "WAITS"  # {"waits": symbol -> {"price", "since", "until"}}: the lower prices asked for


def rsi(closes: Sequence[float]) -> float:
    """Wilder's, of the last close."""
    up = down = 0.0
    for i, (a, b) in enumerate(zip(closes, closes[1:]), 1):
        n = min(i, DAYS)
        up += (max(b - a, 0) - up) / n
        down += (max(a - b, 0) - down) / n
    return 100 * up / (up + down) if up + down else 50.0


def read(candles: Sequence[Candle]) -> dict | None:
    """The numbers behind the six signs. None with too few candles."""
    if len(candles) <= AVERAGE:
        return None
    c, close = candles[-YEAR - 1:], candles[-1].close
    closes = [k.close for k in candles]
    moves = [max(b.high, a.close) - min(b.low, a.close) for a, b in zip(c[-DAYS - 1:], c[-DAYS:])]
    usual = sum(k.volume for k in c[-USUAL - 1:-1]) / USUAL
    return {"over": round(close / (sum(closes[-AVERAGE:]) / AVERAGE) - 1, 6), "rsi": round(rsi(closes), 2), "five": round(close / closes[-6] - 1, 6), "twenty": round(close / closes[-21] - 1, 6),
            "move": round(sum(moves) / DAYS / close, 6), "new_high": close > max(k.high for k in c[:-1]), "volume": round(c[-1].volume / usual, 2) if usual else 0.0}


def signs(p: dict) -> list[dict]:
    """Each sign with its number: `on` = it says the price ran too fast."""
    way = lambda x: f"{'Up' if x >= 0 else 'Down'} {abs(x) * 100:.1f}%"
    return [{"key": "over", "on": p["over"] > OVER, "text": f"{abs(p['over']) * 100:.1f}% {'over' if p['over'] >= 0 else 'under'} its 50-day average", "limit": f"over {OVER:.0%}"},
            {"key": "rsi", "on": p["rsi"] >= RSI, "text": f"RSI {p['rsi']:.1f}", "limit": f"{RSI} or more"},
            {"key": "five", "on": p["five"] > FIVE, "text": f"{way(p['five'])} in 5 days", "limit": f"over {FIVE:.0%}"},
            {"key": "twenty", "on": p["twenty"] > TWENTY, "text": f"{way(p['twenty'])} in 20 days", "limit": f"over {TWENTY:.0%}"},
            {"key": "move", "on": p["move"] > MOVE, "text": f"Moves {p['move'] * 100:.1f}% on an average day", "limit": f"over {MOVE:.1%}"},
            {"key": "volume", "on": p["new_high"] and p["volume"] >= VOLUME, "text": f"{'New 1-year high' if p['new_high'] else 'No new 1-year high'}, {p['volume']:.1f}x its usual volume", "limit": f"a new high on {VOLUME:.0f}x"}]


def ask(close: float, p: dict) -> float:
    return round(close * (1 - p["move"]), 2)


def last_day(since: date) -> date:
    """The last session the lower price counts for."""
    for _ in range(WAIT):
        since = next_session(since)
    return since


def verdict(row: dict) -> dict | None:
    """What to do with a stock that passes: {"kind": "open"} or {"kind": "limit", "price", "since", "until"}. None when the scan
    behind the row didn't read the signs yet."""
    if wait := row.get("wait"):
        return {"kind": "open", "after": wait["price"], "since": wait["since"]} if wait.get("due") else {"kind": "limit", **{k: wait[k] for k in ("price", "since", "until")}}
    if not (p := row["pick"].get("pace")):
        return None
    if sum(s["on"] for s in signs(p)) < STRETCHED:
        return {"kind": "open"}
    since = date.fromisoformat(row["day"])
    return {"kind": "limit", "price": ask(row["close"], p), "since": row["day"], "until": last_day(since).isoformat()}


# ---------- a lower price that was asked for ----------

def waits(store: Store) -> dict[str, dict]:
    return strip_keys(store.get(STATE, WAITS) or {}).get("waits") or {}


def save(store: Store, waiting: dict[str, dict]) -> None:
    book.save(store, STATE, WAITS, {"waits": waiting})


def follow(wait: dict, candles: Sequence[Candle], events: Sequence[splits.Event] = ()) -> dict | None:
    """The wait as it stands after the last candle: `due` when its sessions are over and it is a buy at the next open. None when it
    ended: the price was reached, or that open is over too. A split since then moves the price with it."""
    since = date.fromisoformat(wait["since"])
    price = round(wait["price"] * splits.since(events, since), 2)
    after = [c for c in candles if ist_day(c) > since]
    if any(c.low <= price for c in after[:WAIT]) or len(after) > WAIT:
        return None
    return {**wait, "price": price, **({"due": True} if len(after) == WAIT else {})}
