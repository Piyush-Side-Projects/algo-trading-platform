"""Execution advisor (video 27): order type, spread, slippage in R, stop realism, stop clusters, thin periods.

NSE delivery, swing trading. The five practical changes from the video become checks:
1. Check the spread first: wider than `max_spread_pct` = thin book, avoid market orders.
2. Planned entries at key levels go in as limit orders (you control the price; a market order guarantees a fill,
   not a price).
3. Map the obvious stop clusters (below clean lows / equal lows, above equal highs) and expect price to visit them.
4. Put the stop beyond the crowd and the zone, and size down so the rupee risk stays the same. A stop is a
   pending market order: SL-M fills at market once triggered (can fill below the trigger), SL (stop-limit) caps
   the price but may not fill at all in a fast move or a gap.
5. Respect thin and news periods: the first and last minutes of the NSE session, results / RBI / Budget days.

Depth is optional: without a depth feed the spread and walk checks are skipped and say so.
"""
from __future__ import annotations

from datetime import datetime, time, timedelta, timezone

from pydantic import BaseModel, Field

from app.execution.orderbook import Fill, OrderBook, walk

IST = timezone(timedelta(hours=5, minutes=30))


class ExecThresholds(BaseModel):
    max_spread_pct: float = Field(0.10, ge=0, le=5, description="A spread wider than this % of price = thin book: avoid market orders.")
    open_avoid_minutes: int = Field(15, ge=0, le=120, description="Minutes after the 9:15 open treated as a high-slippage period.")
    close_avoid_minutes: int = Field(15, ge=0, le=120, description="Minutes before the 15:30 close treated as a high-slippage period.")
    thin_market_rule: int = Field(0, ge=0, le=1, description="Risk gate: 1 = refuse market buys in thin / event periods, 0 = advise only.")
    spread_rule: int = Field(1, ge=0, le=1, description="Risk gate: 1 = refuse a market buy when the spread is wider than the limit (needs a depth feed).")
    stop_slippage_pct: float = Field(0.10, ge=0, le=5, description="Expected fill beyond a triggered SL-M stop in normal conditions, % of price.")
    gap_slippage_pct: float = Field(2.0, ge=0, le=20, description="Worst case on an event day or an overnight gap through the stop, % of price.")
    size_for_slippage: int = Field(0, ge=0, le=1, description="1 = size positions on the stop's expected fill, not its trigger, so the rupee risk stays at 1R.")
    cluster_band_pct: float = Field(0.3, ge=0, le=3, description="Retail stops cluster within this % beyond a clean low / equal lows (or above highs).")


class ExecParams(ExecThresholds):
    event_dates: list[str] = Field(default_factory=list, description="Results, RBI policy, Budget days (YYYY-MM-DD): high-slippage days.")


class Period(BaseModel):
    key: str  # "closed" | "pre_open" | "opening" | "regular" | "closing"
    label: str
    thin: bool
    event_day: bool
    detail: str


def period_at(now: datetime, p: ExecParams) -> Period:
    t = now.astimezone(IST)
    hm = t.time()
    ev = t.date().isoformat() in set(p.event_dates)
    open_end = (datetime.combine(t.date(), time(9, 15)) + timedelta(minutes=p.open_avoid_minutes)).time()
    close_start = (datetime.combine(t.date(), time(15, 30)) - timedelta(minutes=p.close_avoid_minutes)).time()
    if t.weekday() >= 5 or hm >= time(15, 30) or hm < time(9, 0):
        k, lab, thin, d = "closed", "Market closed", True, "Orders now are after-market orders: they reach the open, where the book is thinnest."
    elif hm < time(9, 15):
        k, lab, thin, d = "pre_open", "Pre-open auction (9:00–9:15)", True, "Call auction: the price is discovered at 9:15. Use a limit."
    elif hm < open_end:
        k, lab, thin, d = "opening", f"First {p.open_avoid_minutes} minutes", True, "Overnight orders and gaps hit the book at once: wide spreads."
    elif hm >= close_start:
        k, lab, thin, d = "closing", f"Last {p.close_avoid_minutes} minutes", True, "Closing rush; the closing price is the 15:00–15:30 average."
    else:
        k, lab, thin, d = "regular", "Regular session", False, "Normal liquidity."
    if ev:
        thin, d = True, d + " Event day (results / policy / Budget): expect the book to be pulled before the news."
    return Period(key=k, label=lab, thin=thin, event_day=ev, detail=d)


class StopRealism(BaseModel):
    entry: float
    trigger: float
    expected_fill: float  # SL-M in normal conditions
    worst_fill: float  # event day / overnight gap
    planned_risk: float  # per share, entry - trigger
    expected_risk_r: float  # (entry - expected fill) / planned risk
    worst_risk_r: float
    shares_planned: int | None = None  # 1R / planned risk
    shares_slippage_aware: int | None = None  # 1R / expected risk
    note: str


def stop_realism(entry: float, stop: float, p: ExecParams, one_r: float | None = None, book: OrderBook | None = None,
                 qty: int | None = None, event: bool = False) -> StopRealism:
    bull = stop < entry
    sgn = 1 if bull else -1
    slip = p.stop_slippage_pct / 100 * stop
    if book is not None and qty:
        f = walk(book, "SELL" if bull else "BUY", qty, reference=book.best_bid if bull else book.best_ask)
        if f.slippage:
            slip += max(0.0, f.slippage)
    exp_fill = stop - sgn * slip
    worst = stop - sgn * stop * p.gap_slippage_pct / 100
    if event:
        exp_fill = worst
    risk = abs(entry - stop)
    er = abs(entry - exp_fill) / risk if risk else 0
    wr = abs(entry - worst) / risk if risk else 0
    sp = int(one_r // risk) if one_r and risk else None
    sa = int(one_r // abs(entry - exp_fill)) if one_r and exp_fill != entry else None
    return StopRealism(entry=entry, trigger=stop, expected_fill=round(exp_fill, 2), worst_fill=round(worst, 2), planned_risk=round(risk, 2),
                       expected_risk_r=round(er, 3), worst_risk_r=round(wr, 3), shares_planned=sp, shares_slippage_aware=sa,
                       note=("A stop is a pending market order. SL-M sells at market once triggered, so it can fill below the trigger "
                             f"(about {er:.2f}R expected, {wr:.2f}R on a {p.gap_slippage_pct:g}% gap). An SL (stop-limit) order caps the price "
                             "but may not fill at all if price gaps through it, leaving the position open. Check which your broker offers."))


class Cluster(BaseModel):
    side: str  # "sell_stops" (below lows: longs' stops) | "buy_stops" (above highs: shorts' stops)
    level: float
    zone_low: float
    zone_high: float
    kind: str  # "equal" | "swing"
    touches: int
    significance: str


def stop_clusters(pools: list, last: float, band_pct: float) -> list[Cluster]:
    out = []
    for pl in pools:
        if pl.status != "active":
            continue
        if pl.side == "sell_side":
            out.append(Cluster(side="sell_stops", level=pl.level, zone_low=round(pl.level * (1 - band_pct / 100), 2), zone_high=pl.level,
                               kind=pl.kind, touches=pl.touches, significance=pl.significance))
        else:
            out.append(Cluster(side="buy_stops", level=pl.level, zone_low=pl.level, zone_high=round(pl.level * (1 + band_pct / 100), 2),
                               kind=pl.kind, touches=pl.touches, significance=pl.significance))
    return sorted(out, key=lambda c: abs(c.level - last))


def stop_in_cluster(stop: float, entry: float, clusters: list[Cluster]) -> Cluster | None:
    bull = stop < entry
    for c in clusters:
        if (c.side == "sell_stops") == bull and c.zone_low <= stop <= c.zone_high:
            return c
    return None


class Check(BaseModel):
    key: str
    passed: bool | None
    detail: str


class Advice(BaseModel):
    symbol: str
    side: str
    quantity: int
    period: Period
    depth_source: str  # "none" | "simulated" | broker name
    best_bid: float | None = None
    best_ask: float | None = None
    spread: float | None = None
    spread_pct: float | None = None
    market_fill: Fill | None = None
    slippage_r: float | None = None  # market-order slippage as a share of the planned 1R
    recommended: str  # "LIMIT" | "MARKET"
    limit_price: float | None = None
    reasons: list[str]
    stop: StopRealism | None = None
    cluster: Cluster | None = None
    clusters: list[Cluster] = []
    checklist: list[Check] = []


def advise(symbol: str, side: str, qty: int, now: datetime, p: ExecParams, book: OrderBook | None, entry: float | None = None,
           stop: float | None = None, one_r: float | None = None, clusters: list[Cluster] | None = None) -> Advice:
    per = period_at(now, p)
    reasons: list[str] = []
    fill = walk(book, side, qty) if book else None
    wide = bool(book and book.spread_pct is not None and book.spread_pct > p.max_spread_pct)
    risk = abs(entry - stop) if entry and stop else None
    slip_r = round(fill.slippage / risk, 3) if fill and fill.slippage is not None and risk else None
    if book is None:
        reasons.append("No depth feed: spread and slippage can't be checked from candles. Use a limit order.")
    elif wide:
        reasons.append(f"Spread {book.spread_pct:.3f}% is wider than {p.max_spread_pct:g}%: a thin book. Avoid market orders.")
    if entry is not None:
        reasons.append(f"Planned entry at a key level: rest a limit at {entry:,.2f} (a price, not a fill).")
    if per.thin:
        reasons.append(f"{per.label}: {per.detail}")
    if fill and fill.unfilled > 0:
        reasons.append(f"The visible book only fills {fill.filled:g} of {qty}: a market order would walk far past the levels shown.")
    rec = "LIMIT" if (book is None or wide or entry is not None or per.thin or (fill and fill.unfilled > 0)) else "MARKET"
    if rec == "MARKET":
        reasons.append("Tight spread, regular session, small size: a market order costs little here.")
    sr = stop_realism(entry, stop, p, one_r, book, qty, per.event_day) if entry and stop else None
    cl = stop_in_cluster(stop, entry, clusters or []) if entry and stop else None
    near = (clusters or [])[:6]
    checks = [
        Check(key="spread", passed=None if book is None else not wide,
              detail="No depth feed." if book is None else f"Spread {book.spread:g} ({book.spread_pct:.3f}%)."),
        Check(key="limit_for_planned", passed=rec == "LIMIT" if entry is not None else None,
              detail="Limit order at the planned level." if entry is not None else "No planned entry given."),
        Check(key="clusters_mapped", passed=bool(clusters), detail=f"{len(clusters or [])} stop clusters mapped from the chart."),
        Check(key="stop_beyond_crowd", passed=None if not (entry and stop) else cl is None,
              detail=("No stop given." if not (entry and stop) else
                      f"Stop {stop:,.2f} sits inside the stop cluster at {cl.level:,.2f} ({cl.zone_low:,.2f}–{cl.zone_high:,.2f}): move it beyond the zone and sweep, and size down."
                      if cl else "Stop is beyond the obvious clusters.")),
        Check(key="thin_hours", passed=not per.thin, detail=per.detail),
    ]
    return Advice(symbol=symbol, side=side, quantity=qty, period=per, depth_source=book.source if book else "none",
                  best_bid=book.best_bid if book else None, best_ask=book.best_ask if book else None,
                  spread=book.spread if book else None, spread_pct=book.spread_pct if book else None, market_fill=fill,
                  slippage_r=slip_r, recommended=rec, limit_price=entry if rec == "LIMIT" else None, reasons=reasons, stop=sr,
                  cluster=cl, clusters=near, checklist=checks)


def gate_reason(now: datetime, p: ExecParams, book: OrderBook | None, is_market: bool) -> str | None:
    """Why the risk gate refuses a market buy on execution grounds, or None."""
    if not is_market:
        return None
    if p.spread_rule and book is not None and book.spread_pct is not None and book.spread_pct > p.max_spread_pct:
        return (f"spread {book.spread_pct:.3f}% is wider than {p.max_spread_pct:g}% (thin book): use a limit order, "
                "a market order would pay the spread and slip")
    per = period_at(now, p)
    if p.thin_market_rule and per.thin:
        return f"{per.label.lower()}: high-slippage period. Use a limit order, or wait for the regular session"
    return None


def example(equity: float = 1_000_000, risk_pct: float = 1.0) -> dict:
    """Video 27's 4H example as rupees ÷ 10. Obvious swing low ₹6,350, demand ₹6,300–6,330 below it.
    Beginner: market buy ₹6,350, stop ₹6,340 inside the retail stop cluster → the sweep to ₹6,320 stops him out.
    Aware: waits for the cascade (wick to ₹6,320 into demand, volume spike) and a close back above ₹6,350, then a
    limit ₹6,360 on a minor pullback, stop ₹6,290 below the zone and sweep, target ₹6,570 below equal highs → 3R."""
    one_r = equity * risk_pct / 100
    rows = []
    for name, kind, entry, stop, target, res, why in (
            ("Beginner", "market", 6350.0, 6340.0, 6570.0, -1.0, "Stop inside the cluster under the obvious low; the sweep fills it (an SL-M can fill lower still)."),
            ("Order-book aware", "limit", 6360.0, 6290.0, 6570.0, 3.0, "Waited for the stop cascade into demand and a close back above, limit on the pullback.")):
        shares = int(one_r // (entry - stop))
        rows.append({"trader": name, "order": kind, "entry": entry, "stop": stop, "target": target, "shares": shares,
                     "position": shares * entry, "result_r": res, "result_rupees": res * shares * (entry - stop), "note": why})
    return {"swing_low": 6350.0, "demand": [6300.0, 6330.0], "sweep_low": 6320.0, "equal_highs": 6580.0, "rows": rows,
            "slippage_demo": {"levels": [[64001, 0.5], [64005, 0.8], [64010, 0.7]], "qty": 2, "chart": 64000},
            "note": ("The beginner's ₹10 stop needs 1,000 shares (₹63.5 lakh) for 1R: more than the account. The aware trader "
                     "keeps the same ₹10,000 risk with a wider stop and 142 shares. On a ₹10 lakh account the 50% position cap "
                     "allows 78 shares for both, so the aware trade risks about 0.55R there (a smaller win, same idea).")}
