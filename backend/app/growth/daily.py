"""The evening price check of every followed and held stock, after the scan has loaded the day's prices: a hard fall asks him to look
for the reason. The breakout checks are kept for the list's panel; they give no buy call any more (app/picks does)."""
from __future__ import annotations

from collections.abc import Callable

from app.backtest import strong
from app.backtest.exits import average_at
from app.backtest.signals import ist_day
from app.cloud.store import Store
from app.core.models import Candle
from app.growth import book

FALL, FALL_VOLUME = -12, 2  # % in a day on this multiple of the usual volume


def read(bars: list[Candle], rising: bool | None) -> dict | None:
    """The buy checks on the last candle. None with too few candles."""
    if len(bars) < 51:
        return None
    last, closes = bars[-1], [c.close for c in bars]
    average = average_at(closes, len(closes) - 1, 50)
    high = max(c.high for c in bars[-1 - strong.HIGH_DAYS:-1])
    usual = sum(c.volume for c in bars[-21:-1]) / 20
    volume = last.volume / usual if usual else 0.0
    place = (last.close - last.low) / (last.high - last.low) if last.high > last.low else 0.0
    checks = [
        ("high", last.close > high, f"Closed {'above' if last.close > high else 'under'} its 20-day high of ₹{high:,.2f}"),
        ("volume", volume >= strong.LEAD_VOLUME, f"Volume {int(volume * 10) / 10:g}x its usual ({strong.LEAD_VOLUME:g}x needed)"),
        ("close", place >= strong.LEAD_CLOSE, f"Closed {int(place * 100)}% of the way up the day's range ({strong.LEAD_CLOSE:.0%} needed)"),
        ("trend", last.close > average, f"Closed {'above' if last.close > average else 'under'} its 50-day average of ₹{average:,.2f}"),
        ("nifty", rising, "Nifty 50 not checked tonight" if rising is None else f"Nifty 50 {'above' if rising else 'under'} its 50-day average"),
    ]
    return {"day": ist_day(last).isoformat(), "close": last.close, "change": round((last.close / closes[-2] - 1) * 100, 2), "volume": round(volume, 2),
            "beat": round(max(c.high for c in bars[-strong.HIGH_DAYS:]), 2), "ready": all(ok is True for _, ok, _ in checks),
            "checks": [{"key": k, "ok": ok, "text": t} for k, ok, t in checks]}


def run(store: Store, history: Callable[[str], list[Candle]], held: list[str]) -> dict:
    """`history(symbol)`: its Daily candles, ValueError when none are stored yet."""
    head, _ = store.latest_scan()
    rising, as_of = ((head or {}).get("market") or {}).get("rising"), (head or {}).get("as_of")
    rows, out = book.followed(store), {"checked": 0, "no_prices": []}
    for sym in dict.fromkeys([*rows, *held]):
        try:
            p = read(history(sym), rising)
        except ValueError:
            p = None
        if p is None:
            out["no_prices"].append(sym)
            continue
        out["checked"] += 1
        fresh = as_of is None or p["day"] == as_of
        if fresh and p["change"] <= FALL and p["volume"] >= FALL_VOLUME:
            _fall(store, sym, p, sym in held)
        if sym in rows:
            book.save(store, book.PRICE, sym, p)
    return out


def _fall(store: Store, sym: str, p: dict, held: bool) -> None:
    from app.growth import news

    row = {"symbol": sym, "at": f"{p['day']}T15:30:00+05:30", "level": "serious", "kind": "fall", "title": f"Fell {abs(p['change']):.0f}% in a day on {p['volume']:.1f}x volume",
           "text": "Look for the reason in its filings and the news.", "link": None}
    if book.add_news(store, row, "fall"):
        news.alert(store, row, held)
