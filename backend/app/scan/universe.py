"""Which stocks the evening scan trades: Nifty 200 (Nifty 100 large caps + Nifty Midcap 100), cut down weekly by hard
filters so low-quality scrips never reach the Universe tab, plus soft flags shown as badges.

Hard filters (re-run every `universe_refresh_days`, default 7):
  1. Series EQ only (BE / BZ trade-to-trade excluded), from the day's bhavcopy.
  2. Not under NSE ASM or GSM surveillance.
  3. 20-day average daily turnover >= `min_turnover_cr` crore (default 25; the suggested range is 25-50).
  4. Last close >= `min_price` (default ₹100).
  5. At least `min_history_days` (60, about 3 months) daily bars: the least the Daily structure and 7-stage read need.
     New listings are kept; until about 6 months of Weekly candles exist their Weekly trend can't form, so they stay
     in Universe with a "new listing" reason instead of a made-up bias.
When a check's source can't be reached (NSE often refuses cloud servers), that filter is reported as "not checked"
instead of silently passing or failing everyone.

Badges (every run): sector (NSE industry), results within 3 sessions, in the F&O ban list.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from app.core.models import Candle

# Used only when the Nifty 200 list can't be downloaded and nothing was stored yet (ISINs come from the bhavcopy).
STARTER = [
    "ADANIENT", "ADANIPORTS", "APOLLOHOSP", "ASIANPAINT", "AXISBANK", "BAJAJ-AUTO", "BAJFINANCE", "BAJAJFINSV", "BEL",
    "BHARTIARTL", "CIPLA", "COALINDIA", "DRREDDY", "EICHERMOT", "ETERNAL", "GRASIM", "HCLTECH", "HDFCBANK", "HDFCLIFE",
    "HINDALCO", "HINDUNILVR", "ICICIBANK", "INDIGO", "INFY", "ITC", "JIOFIN", "JSWSTEEL", "KOTAKBANK", "LT", "M&M",
    "MARUTI", "MAXHEALTH", "NESTLEIND", "NTPC", "ONGC", "POWERGRID", "RELIANCE", "SBILIFE", "SBIN", "SHRIRAMFIN",
    "SUNPHARMA", "TATACONSUM", "TMPV", "TATASTEEL", "TCS", "TECHM", "TITAN", "TRENT", "ULTRACEMCO", "WIPRO",
]
CRORE = 1e7


@dataclass
class FilterRules:
    min_turnover_cr: float = 25.0
    min_price: float = 100.0
    min_history_days: int = 60
    turnover_days: int = 20


@dataclass
class FilterInputs:
    series: dict[str, str] | None  # symbol -> series from today's bhavcopy (None = bhavcopy unavailable)
    surveillance: set[str] | None  # ASM + GSM symbols (None = not checked)
    notes: dict[str, str] = field(default_factory=dict)


def avg_turnover(daily: list[Candle], days: int) -> float:
    last = daily[-days:]
    return sum(c.close * c.volume for c in last) / len(last) if last else 0.0


def apply_filters(candidates: list[dict], daily: dict[str, list[Candle]], inp: FilterInputs, rules: FilterRules) -> tuple[list[dict], list[dict]]:
    """Split candidates ({"symbol", "isin", ...}) into members and exclusions (with every failed reason)."""
    members, excluded = [], []
    for c in candidates:
        bars = daily.get(c["isin"], [])
        why = []
        if inp.series is not None and inp.series.get(c["symbol"], "EQ") != "EQ":
            why.append(f"series {inp.series[c['symbol']]} (trade-to-trade)")
        if inp.surveillance is not None and c["symbol"] in inp.surveillance:
            why.append("under ASM/GSM surveillance")
        if len(bars) < rules.min_history_days:
            why.append(f"only {len(bars)} daily bars (needs {rules.min_history_days})")
        if bars and bars[-1].close < rules.min_price:
            why.append(f"price ₹{bars[-1].close:,.2f} under ₹{rules.min_price:,.0f}")
        t = avg_turnover(bars, rules.turnover_days) / CRORE
        if bars and t < rules.min_turnover_cr:
            why.append(f"{rules.turnover_days}-day turnover ₹{t:,.1f} cr under ₹{rules.min_turnover_cr:,.0f} cr")
        row = {**c, "turnover_cr": round(t, 1), "last_close": bars[-1].close if bars else None}
        (excluded if why else members).append({**row, "reasons": why} if why else row)
    return members, excluded


def sessions_until(today: date, when: date) -> int:
    """Weekday sessions from today to `when` (0 = today). Holidays are ignored, so it can undercount by one."""
    if when < today:
        return -1
    n, d = 0, today
    while d < when:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n += 1
    return n


def badges(symbol: str, sector: str | None, today: date, results: dict[str, str] | None, fo_ban: set[str] | None,
           results_window: int = 3) -> list[dict]:
    out = []
    if sector:
        out.append({"kind": "sector", "label": sector})
    if results is None:
        out.append({"kind": "results", "label": "Results date not checked", "level": "unknown"})
    elif symbol in results:
        n = sessions_until(today, date.fromisoformat(results[symbol]))
        if 0 <= n <= results_window:
            out.append({"kind": "results", "label": f"Results in {n} session{'s' if n != 1 else ''} ({results[symbol]})", "level": "warn"})
    if fo_ban is None:
        out.append({"kind": "fo_ban", "label": "F&O ban not checked", "level": "unknown"})
    elif symbol in fo_ban:
        out.append({"kind": "fo_ban", "label": "In F&O ban", "level": "warn"})
    return out
