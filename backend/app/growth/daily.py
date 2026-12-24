"""The evening price check of every followed multibagger, after the scan has loaded the day's prices.

Time to buy = the same strength the live rules look for, without their "strongest stocks" ranking, which only covers the index:
a close above the 20-day high on high volume, near the top of the day, above the 50-day average, while the Nifty 50 rises."""
from __future__ import annotations

from collections.abc import Callable
from datetime import date

from app.backtest import strong
from app.backtest.exits import average_at
from app.backtest.signals import ist_day
from app.calls.breakout import next_session
from app.cloud.store import Store
from app.core.models import Candle
from app.growth import book, hold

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
    figures, news, out = book.by_symbol(store, book.FIGURES), book.news(store), {"checked": 0, "ready": [], "no_prices": []}
    rows, filed = book.followed(store), book.by_symbol(store, book.FILED)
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
            news = book.news(store)
        if sym not in rows:
            continue
        book.save(store, book.PRICE, sym, p)
        if p["ready"] and fresh and book.checked(rows[sym], filed.get(sym)) and sym not in held and not book.to_review(news.get(sym, [])):
            out["ready"].append(sym)
            _buy(store, sym, p, hold.full_pct((figures.get(sym) or {}).get("market_cap")))
    return out


def _buy(store: Store, sym: str, p: dict, pct: int) -> None:
    day = date.fromisoformat(p["day"])
    store.add_alert("growth_buy", f"{sym}: time to buy the first half", f"It broke out at ₹{p['close']:,.2f}. Buy at the open on {next_session(day):%d %b} with about {pct / 2:g}% of your account, "
                    f"half of the {pct}% limit for it. Then set the stop-loss at ₹{hold.stop_for(p['close']):,.2f} on Kite. Add the rest after the next good results.",
                    symbol=sym, dedupe=f"growthbuy#{sym}#{day.isocalendar().year}-{day.isocalendar().week}")


def _fall(store: Store, sym: str, p: dict, held: bool) -> None:
    from app.growth import news

    row = {"symbol": sym, "at": f"{p['day']}T15:30:00+05:30", "level": "serious", "kind": "fall", "title": f"Fell {abs(p['change']):.0f}% in a day on {p['volume']:.1f}x volume",
           "text": "Look for the reason in its filings and the news.", "link": None}
    if book.add_news(store, row, "fall"):
        news.alert(store, row, held)
