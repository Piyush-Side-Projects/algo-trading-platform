"""The Report tab: what the portfolio is worth, how it has done against the Nifty 50, where the money sits by sector,
and how the system's entry calls have played out.

Definitions (also in the PR description and the UI tooltips):
- Portfolio value: Kite cash plus shares at their last price (app/broker/base.py, account_value). Not shown while Kite
  is not connected.
- Unrealised P&L: open positions at the last price minus what was paid for them.
- Realised P&L: sell price minus buy price, times shares, for every exit booked from Kite.
- Equity curve: rebuilt day by day from the booked trades (cash + shares held x that day's close), starting from today's
  Kite account value less the P&L of every booked trade, so it ends at the real value. Needs Kite to be connected.
  Money added to or taken out of the account since the first trade is not separated out.
- CAGR: (last equity / first equity) ^ (365 / days) - 1. Needs at least MIN_CAGR_DAYS days, else not shown.
- Alpha vs Nifty: portfolio return minus Nifty 50 return over the same days (percentage points; no beta adjustment).
- Max drawdown: the largest fall from a running peak of the equity curve.
- Allocation by sector: value of each open position grouped by its NSE sector (from the universe), share of the total.
- Call scorecard: for every entry call the evening scan issued, the daily bars after the call decide it: a hit when
  price reaches T1 (or the final target when there is no T1) before the stop, a miss when the low reaches the stop
  first (both on the same day counts as a miss), open otherwise. Breakout calls have no target: 2x the risk is their T1
  here, only to score them. Hit rate = hits / (hits + misses); miss rate is
  the rest. Open calls are not in either rate.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Callable, Literal

from pydantic import BaseModel

from app.core.models import Candle
from app.report.edge import Edge, build_edge
from app.risk.psychology import TradeRecord

IST = timezone(timedelta(hours=5, minutes=30))
NIFTY = "NIFTY50"  # key the evening job stores the Nifty 50 index (NSE index files) under
MIN_CAGR_DAYS = 30


class Metrics(BaseModel):
    source: Literal["kite", "app"]  # where portfolio value / unrealised came from
    portfolio_value: float | None = None
    unrealised_pnl: float | None = None
    realised_pnl: float | None = None
    cagr_pct: float | None = None
    alpha_pct: float | None = None
    portfolio_return_pct: float | None = None
    nifty_return_pct: float | None = None
    max_drawdown_pct: float | None = None
    days: int = 0


class CurvePoint(BaseModel):
    date: str
    portfolio: float  # rebased to 100 on the first day
    nifty: float | None = None


class SectorSlice(BaseModel):
    sector: str
    value: float
    pct: float
    symbols: list[str]


class CallOutcome(BaseModel):
    symbol: str
    as_of: str
    entry: float | None = None
    stop: float | None = None
    target: float | None = None
    outcome: Literal["hit", "miss", "open"]
    closed_on: str | None = None
    setup: str  # which setup gave the call


class Scorecard(BaseModel):
    total: int = 0
    hits: int = 0
    misses: int = 0
    open: int = 0
    hit_rate_pct: float | None = None
    miss_rate_pct: float | None = None
    calls: list[CallOutcome] = []


class Report(BaseModel):
    metrics: Metrics
    curve: list[CurvePoint] = []
    sectors: list[SectorSlice] = []
    scorecard: Scorecard = Scorecard()
    edge: Edge = Edge()
    notes: list[str] = []


def ist_day(ts: datetime) -> date:
    return (ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)).astimezone(IST).date()


# ---------- equity curve ----------

def equity_curve(records: list[TradeRecord], capital: float, closes: Callable[[str], dict[date, float]],
                 days: list[date]) -> list[tuple[date, float]]:
    """Cash + shares held x close, for each trading day from the first trade. A day without a close for a stock
    uses its last known close (or the fill price before any)."""
    trades = [r for r in records if r.opened_at and r.fill_price and r.quantity]
    if not trades:
        return []
    start = min(ist_day(r.opened_at) for r in trades)
    days = [d for d in days if d >= start]
    if not days or days[0] != start:
        days = [start, *days]
    events: list[tuple[date, str, int, float]] = []  # day, symbol, +shares bought / -shares sold, price
    for r in trades:
        events.append((ist_day(r.opened_at), r.symbol, r.quantity, r.fill_price))
        events += [(ist_day(x.ts), r.symbol, -x.quantity, x.price) for x in r.exits]
    events.sort(key=lambda e: e[0])
    px = {s: closes(s) for s in {r.symbol for r in trades}}
    last: dict[str, float] = {}
    held: dict[str, int] = {}
    cash, i, out = capital, 0, []
    for d in days:
        while i < len(events) and events[i][0] <= d:
            _, s, q, p = events[i]
            cash -= q * p
            held[s] = held.get(s, 0) + q
            last.setdefault(s, p)
            i += 1
        for s in held:
            if d in px[s]:
                last[s] = px[s][d]
        out.append((d, cash + sum(q * last.get(s, 0.0) for s, q in held.items() if q)))
    return out


def max_drawdown_pct(values: list[float]) -> float | None:
    if len(values) < 2:
        return None
    peak, worst = values[0], 0.0
    for v in values:
        peak = max(peak, v)
        if peak > 0:
            worst = min(worst, v / peak - 1)
    return round(worst * 100, 2)


def cagr_pct(first: float, last: float, days: int) -> float | None:
    if days < MIN_CAGR_DAYS or first <= 0 or last <= 0:
        return None
    return round(((last / first) ** (365 / days) - 1) * 100, 2)


# ---------- call scorecard ----------

def judge_call(call: dict, bars: list[Candle]) -> CallOutcome:
    target = call.get("t1") or call.get("final")
    stop, as_of = call.get("stop"), str(call.get("as_of") or "")[:10]
    out = CallOutcome(symbol=call["symbol"], as_of=as_of, entry=call.get("entry"), stop=stop, target=target, outcome="open",
                      setup=call.get("model") or "seven_stage")  # calls carry their setup since the breakout rules; only the 7-step scan gave any before
    if not as_of or stop is None or target is None:
        return out
    start = date.fromisoformat(as_of)
    if call.get("ask"):  # the day price: bought at it that day, else at that day's close
        first = next((b for b in bars if ist_day(b.ts) > start), None)
        if first is None:
            return out
        if first.low > out.entry:
            up = first.close / out.entry
            stop, target, start = stop * up, target * up, ist_day(first.ts)
            out = out.model_copy(update={"entry": first.close, "stop": round(stop, 2), "target": round(target, 2)})
    if call.get("until"):  # calls before 30 Dec 2026: a lower price was asked: the trade starts on the day it was reached
        hit = next((d for b in bars if start < (d := ist_day(b.ts)) <= date.fromisoformat(call["until"]) and b.low <= out.entry), None)
        if hit is None:
            return out
        start = hit - timedelta(days=1)
    for b in bars:
        d = ist_day(b.ts)
        if d <= start:
            continue
        if b.low <= stop:
            return out.model_copy(update={"outcome": "miss", "closed_on": d.isoformat()})
        if b.high >= target:
            return out.model_copy(update={"outcome": "hit", "closed_on": d.isoformat()})
    return out


def scorecard(calls: list[dict], history: Callable[[str], list[Candle]]) -> Scorecard:
    rows: list[CallOutcome] = []
    for c in calls:
        if c.get("kind", "entry") != "entry" or not c.get("symbol"):
            continue
        try:
            bars = history(c["symbol"])
        except ValueError:
            bars = []
        rows.append(judge_call(c, bars))
    rows.sort(key=lambda r: r.as_of, reverse=True)
    hits = sum(r.outcome == "hit" for r in rows)
    misses = sum(r.outcome == "miss" for r in rows)
    done = hits + misses
    return Scorecard(total=len(rows), hits=hits, misses=misses, open=len(rows) - done,
                     hit_rate_pct=round(hits / done * 100, 1) if done else None,
                     miss_rate_pct=round(misses / done * 100, 1) if done else None, calls=rows)


# ---------- sectors ----------

def sectors(positions: list[tuple[str, float]], sector_of: Callable[[str], str | None]) -> list[SectorSlice]:
    total = sum(v for _, v in positions if v > 0)
    if total <= 0:
        return []
    by: dict[str, tuple[float, list[str]]] = {}
    for sym, v in positions:
        if v <= 0:
            continue
        name = sector_of(sym) or "Unclassified"
        val, syms = by.get(name, (0.0, []))
        by[name] = (val + v, [*syms, sym])
    out = [SectorSlice(sector=k, value=round(v, 2), pct=round(v / total * 100, 1), symbols=sorted(s)) for k, (v, s) in by.items()]
    return sorted(out, key=lambda x: x.value, reverse=True)


# ---------- assembly ----------

def build_report(*, records: list[TradeRecord], app_unrealised: float,
                 app_positions: list[tuple[str, float]], kite: dict | None, history: Callable[[str], list[Candle]],
                 calls: list[dict], sector_of: Callable[[str], str | None], risk: dict | None = None) -> Report:
    """`kite` = {"holdings": [Holding], "value": account value} when Kite is connected, else None. `risk` = the inputs of
    app/report/edge.build_edge other than records / curve / drawdown (risk per trade now, loss limits used, ...)."""
    notes: list[str] = []

    def closes(sym: str) -> dict[date, float]:
        try:
            return {ist_day(c.ts): c.close for c in history(sym)}
        except ValueError:
            return {}

    nifty = closes(NIFTY)
    if not nifty:
        notes.append("Nifty 50 history isn't stored yet; the evening scan saves it.")
    today = datetime.now(IST).date()
    days = sorted(d for d in nifty if d <= today) or [today]
    realised = sum((x.price - r.fill_price) * x.quantity for r in records if r.fill_price for x in r.exits)
    curve: list[tuple[date, float]] = []
    if kite is not None:
        start = kite["value"] - realised - app_unrealised
        curve = equity_curve(records, start, closes, days) if start > 0 else []
    else:
        notes.insert(0, "Log in to Kite to see your portfolio value and its curve.")
    if kite is not None:
        unreal = sum(h.pnl for h in kite["holdings"])
        held = [(h.symbol, h.quantity * h.last_price) for h in kite["holdings"]]
        m = Metrics(source="kite", portfolio_value=round(kite["value"], 2), unrealised_pnl=round(unreal, 2))
    else:
        held = app_positions
        m = Metrics(source="app", unrealised_pnl=round(app_unrealised, 2))
    m.realised_pnl = round(realised, 2)

    points: list[CurvePoint] = []
    if len(curve) >= 2:
        first_d, first_v = curve[0]
        last_d, last_v = curve[-1]
        m.days = (last_d - first_d).days
        m.portfolio_return_pct = round((last_v / first_v - 1) * 100, 2) if first_v > 0 else None
        m.cagr_pct = cagr_pct(first_v, last_v, m.days)
        m.max_drawdown_pct = max_drawdown_pct([v for _, v in curve])
        n0 = next((nifty[d] for d, _ in curve if d in nifty), None)
        nl = next((nifty[d] for d, _ in reversed(curve) if d in nifty), None)
        if n0 and nl and m.portfolio_return_pct is not None:
            m.nifty_return_pct = round((nl / n0 - 1) * 100, 2)
            m.alpha_pct = round(m.portfolio_return_pct - m.nifty_return_pct, 2)
        points = [CurvePoint(date=d.isoformat(), portfolio=round(v / first_v * 100, 2) if first_v > 0 else 100.0,
                             nifty=round(nifty[d] / n0 * 100, 2) if n0 and d in nifty else None) for d, v in curve]
    edge = build_edge(records=records, curve=curve, max_drawdown_pct=m.max_drawdown_pct, **risk) if risk else Edge()
    return Report(metrics=m, curve=points, sectors=sectors(held, sector_of), scorecard=scorecard(calls, history), edge=edge,
                  notes=notes)
