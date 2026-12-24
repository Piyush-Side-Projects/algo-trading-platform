"""Which list a stock is on tonight.

- Universe: worth ₹5,000 to 60,000 crore, profit of the last four quarters up over 25% in a year and 10% in 6 months, and enough trading.
- Radar: the company passes too (company.py). An open check keeps it here: it is shown, and there is no buy until it is answered.
- Opportunity: no check open, the price is strong, and there is a reason to buy now: company news in the last sessions, or a price
  close to its 50-day average, where a buy risks least for what it can make."""
from __future__ import annotations

from collections.abc import Sequence

from app.backtest.exits import average_at
from app.backtest.signals import ist_day
from app.core.models import Candle
from app.picks import company
from app.picks.profits import NEWS_DAYS

VALUE = (5_000, 60_000)  # crore
YEAR_UP, HALF_UP = 0.25, 0.10
TOO_MUCH = 5.0  # growth above 500% is a company coming back from nearly no profit
TURNOVER = 5  # crore a day, average of 20 sessions
SIX_MONTHS, STRONG = 124, 0.20
YEAR, NEAR_HIGH = 250, 0.90
AVERAGE, CLOSE_BY = 50, 0.05
EMPTY = {"six": None, "average": None, "over": None, "why": None}  # the store leaves out what is None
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
    why = {"kind": "news", "day": news[0], "text": news[1]} if news else {"kind": "price", "text": f"The price is only {pct(over)} over its 50-day average" if over >= 0.005 else "The price is right at its 50-day average"} \
        if over is not None and 0 <= over <= CLOSE_BY else None
    return {"day": ist_day(candles[-1]).isoformat(), "value": numbers[0], "pe": numbers[1], "year": numbers[2], "half": numbers[3],
            "six": round(six, 4) if six is not None else None, "high": round(high, 2), "average": round(average, 2) if average else None,
            "over": round(over, 4) if over is not None else None, "strong": strong, "why": why}


def away(over: float) -> str:
    """Against the 50-day average, exact enough to stand next to its limit."""
    return f"{abs(over) * 100:.1f}% {'over' if over >= 0 else 'under'} its 50-day average"


def number_checks(p: dict) -> list[dict]:
    return [{"key": "value", "ok": True, "text": f"Worth ₹{p['value']:,.0f} crore, at {p['pe']:.0f} times its yearly profit"},
            {"key": "profit", "ok": True, "text": f"Yearly profit up {pct(p['year'])}, and {pct(p['half'])} in the last 6 months"}]


def price_checks(p: dict) -> list[dict]:
    six, under, over = p["six"], 1 - p["close"] / p["high"] if p.get("close") else 0, p["over"]
    if six is None:
        return [{"key": "strong", "ok": None, "text": "Listed under 6 months ago: its price can't be judged yet"}]
    return [
        {"key": "strong", "ok": six > STRONG, "text": f"Price {'up' if six >= 0 else 'down'} {pct(six)} in 6 months ({pct(STRONG)} up needed)"},
        {"key": "high", "ok": p["close"] >= NEAR_HIGH * p["high"], "text": f"{pct(under)} under its 1-year high ({pct(1 - NEAR_HIGH)} at most)"},
        {"key": "why", "ok": bool(p["why"]), "text": p["why"]["text"] if p["why"] else
         f"No news in {NEWS_DAYS} sessions, and {away(over)} (0 to {pct(CLOSE_BY)} over is a good price)" if over is not None else f"No news in {NEWS_DAYS} sessions"},
    ]


def wrong_if(symbol: str) -> str:
    own = company.WRONG_IF.get(symbol)
    return "Its profit stops growing, the auditor objects or leaves, or the promoters pledge shares" + (f". Also if {own}." if own else ".")


def place(row: dict, checks: list[dict]) -> dict:
    """The list, and the one line that says what the stock waits for."""
    p, bad, open_ = {**EMPTY, **row["pick"]}, [c for c in checks if c["ok"] is False], [c for c in checks if c["ok"] is None]
    results = [c for c in open_ if c["key"] in company.FROM_RESULTS]
    price = price_checks({**p, "close": row.get("close")})
    now = all(c["ok"] for c in price)
    if any(c["key"] != "news" for c in bad):
        where, why = "universe", next(c["text"] for c in bad if c["key"] != "news") + "."
    elif results and len(results) == len(company.FROM_RESULTS):
        where, why = "universe", "Its results are not read yet. The app reads them tonight."
    elif bad or open_ or not now:
        first = bad[0]["text"] if bad else None
        waits = next((c["text"] for c in price if not c["ok"]), "")
        where = "radar"
        why = f"{first}." if first else f"The price is ready, but {len(open_)} {'check is' if len(open_) == 1 else 'checks are'} open. No buy before that." if now else f"{waits}."
    else:
        where, why = "opportunity", f"{p['why']['text']}."
    return {**row, "list": where, "reason": why, "ready": now, "open": len(open_), "passed": sum(1 for c in checks if c["ok"]), "company": checks,
            "checks": number_checks(p) + price, "wrong_if": wrong_if(row["symbol"])}


def sort_out(rows: list[dict], answers: company.Answers) -> list[dict]:
    """Every scan row on its list, by the answers known now: a check answered since the evening moves the stock at once."""
    rows = [r for r in rows if r.get("pick") or r.get("notice") or r.get("list") == "own"]  # others are from a scan before this setup
    out = [place(r, answers.checks(r["symbol"])) if r.get("pick") else r for r in rows]
    rank = lambda r: (LISTS.index(r.get("list", "own")) if r.get("list") in LISTS else 9, not r.get("ready"), -((r.get("pick") or {}).get("six") or 0), r["symbol"])
    return sorted(out, key=rank)
