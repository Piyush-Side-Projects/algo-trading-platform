"""Which list a stock is on tonight.

- Universe: worth ₹5,000 to 60,000 crore, profit of the last four quarters up over 25% in a year and 10% in 6 months, and enough trading.
- Radar: the company passes too (company.py). An open check keeps it here: it is shown, and there is no buy until it is answered.
- Opportunity: no check open and the price is strong. Every one of them is an order with one price (timing.py): buy at the next open,
  or ask a given lower price for 20 sessions when the stock ran too fast. Company news is shown, and decides nothing."""
from __future__ import annotations

from collections.abc import Sequence
from datetime import date

from app.backtest.exits import average_at
from app.backtest.signals import ist_day
from app.core.models import Candle
from app.picks import company, timing

VALUE = (5_000, 60_000)  # crore
YEAR_UP, HALF_UP = 0.25, 0.10
TOO_MUCH = 5.0  # growth above 500% is a company coming back from nearly no profit
TURNOVER = 5  # crore a day, average of 20 sessions
SIX_MONTHS, STRONG = 124, 0.20
YEAR, NEAR_HIGH = 250, 0.90
AVERAGE = 50
EMPTY = {"six": None, "average": None, "over": None, "news": None, "pace": None}  # the store leaves out what is None
LISTS = ("opportunity", "radar", "universe", "own")  # own: held, or on the older Multibagger list, but not passing the numbers


def growing(numbers: Sequence) -> bool:
    """`numbers` as in profits.read: value, P/E, growth in a year, growth in 6 months."""
    value, _, year, half = numbers
    return VALUE[0] <= value < VALUE[1] and year is not None and half is not None and YEAR_UP < year < TOO_MUCH and half > HALF_UP


def pct(x: float) -> str:
    return f"{abs(x) * 100:.0f}%"


def read_price(numbers: Sequence, candles: Sequence[Candle], news: tuple[str, str] | None) -> dict | None:
    """The stock's own numbers tonight; None without enough trading. `news`: (day, title) of the last sessions."""
    if len(candles) < 20 or sum(c.close * c.volume for c in candles[-20:]) / 20 < TURNOVER * 1e7:
        return None
    closes = [c.close for c in candles]
    close, high = closes[-1], max(c.high for c in candles[-YEAR:])
    six = close / closes[-1 - SIX_MONTHS] - 1 if len(closes) > SIX_MONTHS else None
    average = average_at(closes, len(closes) - 1, AVERAGE) if len(closes) >= AVERAGE else None
    over = close / average - 1 if average else None
    strong = six is not None and six > STRONG and close >= NEAR_HIGH * high
    return {"day": ist_day(candles[-1]).isoformat(), "value": numbers[0], "pe": numbers[1], "year": numbers[2], "half": numbers[3],
            "six": round(six, 4) if six is not None else None, "high": round(high, 2), "average": round(average, 2) if average else None,
            "over": round(over, 4) if over is not None else None, "strong": strong,
            "news": {"day": news[0], "text": news[1]} if news else None, "pace": timing.read(candles)}


def number_checks(p: dict) -> list[dict]:
    return [{"key": "value", "ok": True, "text": f"Worth ₹{p['value']:,.0f} crore, at {p['pe']:.0f} times its yearly profit"},
            {"key": "profit", "ok": True, "text": f"Yearly profit up {pct(p['year'])}, and {pct(p['half'])} in the last 6 months"}]


def price_checks(p: dict) -> list[dict]:
    six, under = p["six"], 1 - p["close"] / p["high"] if p.get("close") else 0
    if six is None:
        return [{"key": "strong", "ok": None, "text": "Listed under 6 months ago: its price can't be judged yet"}]
    return [
        {"key": "strong", "ok": six > STRONG, "text": f"Price {'up' if six >= 0 else 'down'} {pct(six)} in 6 months ({pct(STRONG)} up needed)"},
        {"key": "high", "ok": p["close"] >= NEAR_HIGH * p["high"], "text": f"{pct(under)} under its 1-year high ({pct(1 - NEAR_HIGH)} at most)"},
    ]


def wrong_if(symbol: str) -> str:
    own = company.WRONG_IF.get(symbol)
    return "Its profit stops growing, the auditor objects or leaves, or the promoters pledge shares" + (f". Also if {own}." if own else ".")


def say(buy: dict, on: int) -> str:
    """The order in one line."""
    if buy["kind"] == "limit":
        return f"It ran fast ({on} of 6 signs), so ask ₹{buy['price']:,.2f} until {date.fromisoformat(buy['until']):%d %b}. If it isn't reached, buy at the open after that."
    if buy.get("after"):
        return f"₹{buy['after']:,.2f} was not reached in {timing.WAIT} sessions. Cancel that order and buy at the next open."
    return f"It is calm ({on} of 6 signs that it ran too fast). Buy at the next open."


def place(row: dict, checks: list[dict]) -> dict:
    """The list, and the one line that says what the stock waits for."""
    p, bad, open_ = {**EMPTY, **row["pick"]}, [c for c in checks if c["ok"] is False], [c for c in checks if c["ok"] is None]
    results = [c for c in open_ if c["key"] in company.FROM_RESULTS]
    price = price_checks({**p, "close": row.get("close")})
    # an order that waits for its lower price stands while the company passes, also when the dip takes it off its high
    now, buy = bool(row.get("wait")) or all(c["ok"] for c in price), timing.verdict({**row, "pick": p})
    pace = timing.signs(p["pace"]) if p["pace"] else []
    if any(c["key"] != "news" for c in bad):
        where, why = "universe", next(c["text"] for c in bad if c["key"] != "news") + "."
    elif results and len(results) == len(company.FROM_RESULTS):
        where, why = "universe", "Its results are not read yet. The app reads them tonight."
    elif bad or open_ or not now:
        first = bad[0]["text"] if bad else None
        waits = next((c["text"] for c in price if not c["ok"]), "")
        where = "radar"
        why = f"{first}." if first else f"The price is ready, but {len(open_)} {'check is' if len(open_) == 1 else 'checks are'} open. No buy before that." if now else f"{waits}."
    elif buy is None:
        where, why = "radar", "Tonight's scan sets its buy price."
    else:
        where, why = "opportunity", say(buy, sum(s["on"] for s in pace))
    return {**row, "buy": buy if where == "opportunity" else None, "signs": pace, "list": where, "reason": why, "ready": now, "open": len(open_), "passed": sum(1 for c in checks if c["ok"]), "company": checks,
            "checks": number_checks(p) + price, "wrong_if": wrong_if(row["symbol"])}


def sort_out(rows: list[dict], answers: company.Answers) -> list[dict]:
    """Every scan row on its list, by the answers known now: a check answered since the evening moves the stock at once."""
    rows = [r for r in rows if r.get("pick") or r.get("notice") or r.get("list") == "own"]  # others are from a scan before this setup
    out = [place(r, answers.checks(r["symbol"])) if r.get("pick") else r for r in rows]
    # Buys for the open come before the orders that wait, the ones nearest their 50-day average first: with ten places that did best.
    pick = lambda r: r.get("pick") or {}
    best = lambda r: ((r.get("buy") or {}).get("kind") == "limit", pick(r).get("over") or 0) if r.get("list") == "opportunity" else (False, -(pick(r).get("six") or 0))
    rank = lambda r: (LISTS.index(r.get("list", "own")) if r.get("list") in LISTS else 9, not r.get("ready"), *best(r), r["symbol"])
    return sorted(out, key=rank)
