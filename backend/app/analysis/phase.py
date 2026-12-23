"""Market phase: where the stock sits in the four-phase cycle, and which side is pushing now.

Price is a live auction: it moves when one side acts with urgency (buyers paying up into offers, sellers hitting
bids), not because there are "more buyers". The cycle those players leave on the chart:

* Accumulation: a tight sideways range between a clear high and low, low in the bigger range (after a fall), with
  dips being absorbed (long lower wicks, lighter volume on down candles).
* Markup: a clean, efficient move up with large bodies, higher highs and higher lows, and volume behind the up
  candles. A close out of the range on a big, high-volume candle starts it.
* Distribution: a struggling top. Price stalls high in the bigger range with smaller bodies, longer wicks, messy
  volume (heavy down candles) and fading momentum.
* Markdown: a sharp drop, usually faster than the rally before it, large red candles, lower highs and lower lows.

Every read uses only candles up to the bar it describes (no look-ahead). The source gives no numbers, so every
threshold is in `PhaseParams` with a sensible default. Swing use: Weekly and Daily; 4H is secondary.

The phase feeds the calls: no new buy while the Daily is in markdown or clearly in distribution (an early read,
sideways high with few weakness signs, only warns), or the Weekly is in markdown (each switchable), and a stock
accumulating near its range low goes on the Basing list.
"""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from app.core.models import Candle

PHASES = ("accumulation", "markup", "distribution", "markdown")
TF_WORD = {"1w": "Weekly", "1d": "Daily", "4h": "4H", "1h": "1H"}
WINDOW_BY_INTERVAL = {"1w": 12, "1d": 20, "4h": 30}
CONTEXT_BY_INTERVAL = {"1w": 52, "1d": 120, "4h": 120}
HISTORY_BARS = 200  # bars read back to measure how long the current phase has run


class PhaseParams(BaseModel):
    window: int = Field(0, ge=0, le=100, description="Candles read for the phase (0 = by timeframe: 12 Weekly, 20 Daily, 30 on 4H).")
    context: int = Field(0, ge=0, le=500, description="Candles for the bigger range that tells a low range from a high one (0 = 52 Weekly, 120 Daily / 4H).")
    trend_efficiency: float = Field(0.35, ge=0.05, le=1, description="Trending when net move ÷ total path over the window is at least this (1 = a straight line).")
    trend_min_ranges: float = Field(3.0, ge=0.5, le=20, description="Trending also needs a net move of at least this many average candle ranges.")
    range_max_ranges: float = Field(7.0, ge=1, le=30, description="Accumulation / distribution range is tight when its height is at most this many average candle ranges.")
    low_half_pct: float = Field(50, ge=10, le=90, description="A sideways range below this % of the bigger range is accumulation; above it, distribution.")
    large_body_pct: float = Field(0.55, ge=0.2, le=1, description="Markup / markdown candles: average body at least this share of the range.")
    fade_ratio: float = Field(0.7, ge=0.2, le=1, description="Fading momentum: recent average body at most this multiple of the earlier body in the window.")
    wick_share: float = Field(0.55, ge=0.1, le=0.9, description="Long wicks: wicks take at least this share of the candle ranges on average.")
    breakout_body_pct: float = Field(0.6, ge=0.2, le=1, description="Breakout out of a range: the candle's body is at least this share of its range.")
    breakout_volume: float = Field(1.2, ge=1, le=5, description="Breakout out of a range: volume at least this multiple of the average.")
    volume_lookback: int = Field(20, ge=2, le=200, description="Candles for the average volume.")
    aggression_window: int = Field(10, ge=3, le=50, description="Aggression: recent candles read for which side is pushing.")
    aggression_body_pct: float = Field(0.6, ge=0.2, le=1, description="Aggressive candle: body at least this share of the range.")
    aggression_close_pct: float = Field(0.25, ge=0.05, le=0.5, description="Aggressive candle: closes within this share of the range from its high (buyers) or low (sellers).")
    aggression_volume: float = Field(1.2, ge=1, le=5, description="Aggressive candle: volume at least this multiple of the average.")
    aggression_score: float = Field(0.15, ge=0.01, le=1, description="Aggression read: average signed pressure needed to call a side in control.")
    block_distribution: int = Field(1, ge=0, le=1, description="1 = no new buy while the Daily is clearly in distribution (an early read only warns).")
    block_markdown: int = Field(1, ge=0, le=1, description="1 = no new buy while the Daily is in markdown.")
    block_weekly_markdown: int = Field(1, ge=0, le=1, description="1 = no new buy while the Weekly is in markdown.")
    basing_low_pct: float = Field(33, ge=0, le=100, description="Accumulation with price in the lowest this % of its range goes on the Basing list.")

    def resolved_window(self, interval: str) -> int:
        return self.window or WINDOW_BY_INTERVAL.get(interval, 20)

    def resolved_context(self, interval: str) -> int:
        return self.context or CONTEXT_BY_INTERVAL.get(interval, 120)


class PhaseCheck(BaseModel):
    key: str
    met: bool
    detail: str


class PhaseRead(BaseModel):
    interval: str
    phase: str  # accumulation | markup | distribution | markdown
    confidence: str  # "clear" (the signatures agree) | "early" (some are missing)
    candles: int  # how long this phase has held, in candles of this timeframe
    since: datetime
    reason: str  # one plain line
    checks: list[PhaseCheck]
    range_high: float
    range_low: float
    range_pos: float  # where the close sits in the window range, 0 = low, 100 = high
    context_pos: float  # where the close sits in the bigger range


class Aggression(BaseModel):
    side: str  # "buyers" | "sellers" | "none"
    score: float  # average signed pressure, -1 (sellers) .. +1 (buyers)
    buyer_candles: int
    seller_candles: int
    window: int
    reason: str


class PhaseResult(BaseModel):
    current: PhaseRead | None = None  # the chart's own timeframe
    higher: PhaseRead | None = None  # the next timeframe up (Weekly for Daily, Daily for 4H)
    aggression: Aggression | None = None
    buy_block: str | None = None  # why no new buy is allowed in this phase, else None
    basing: bool = False  # accumulating near the range low: worth watching for the sweep


def _avg(xs: list[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def _shape(c: Candle) -> tuple[float, float, float, float]:
    """(body share, upper wick share, lower wick share, close location 0 = low .. 1 = high)."""
    r = c.high - c.low
    if r <= 0:
        return 0.0, 0.0, 0.0, 0.5
    return abs(c.close - c.open) / r, (c.high - max(c.open, c.close)) / r, (min(c.open, c.close) - c.low) / r, (c.close - c.low) / r


def _vol_ratio(candles: list[Candle], t: int, lookback: int) -> float:
    w = [c.volume for c in candles[max(0, t - lookback):t]]
    a = _avg(w)
    return candles[t].volume / a if a > 0 else 0.0


def _pct(x: float) -> str:
    return f"{x:+.1f}%"


def _classify(candles: list[Candle], t: int, w: int, ctx: int, p: PhaseParams, trend: str | None) -> tuple[str, list[PhaseCheck], dict]:
    seg = candles[t - w + 1:t + 1]
    rng = [c.high - c.low for c in seg]
    atr = _avg(rng) or 1e-9
    net = candles[t].close - candles[t - w].close
    path = sum(abs(candles[i].close - candles[i - 1].close) for i in range(t - w + 1, t + 1)) or 1e-9
    eff = abs(net) / path
    move_r = net / atr
    hi, lo = max(c.high for c in seg), min(c.low for c in seg)
    width_r = (hi - lo) / atr
    cseg = candles[max(0, t - ctx + 1):t + 1]
    chi, clo = max(c.high for c in cseg), min(c.low for c in cseg)
    cpos = (candles[t].close - clo) / (chi - clo) * 100 if chi > clo else 50.0
    rpos = (candles[t].close - lo) / (hi - lo) * 100 if hi > lo else 50.0
    shapes = [_shape(c) for c in seg]
    body = _avg([s[0] for s in shapes])
    k = max(3, w // 4)
    body_recent, body_before = _avg([s[0] for s in shapes[-k:]]), _avg([s[0] for s in shapes[:-k]])
    wick = _avg([s[1] + s[2] for s in shapes])
    upper, lower = _avg([s[1] for s in shapes]), _avg([s[2] for s in shapes])
    upv = _avg([c.volume for c in seg if c.close > c.open])
    dnv = _avg([c.volume for c in seg if c.close < c.open])
    pct = net / candles[t - w].close * 100 if candles[t - w].close else 0.0
    up_trend = eff >= p.trend_efficiency and move_r >= p.trend_min_ranges
    dn_trend = eff >= p.trend_efficiency and move_r <= -p.trend_min_ranges

    # A breakout out of the range the earlier candles built: the start of markup / markdown.
    pre = candles[t - w + 1:t]
    phi, plo = max(c.high for c in pre), min(c.low for c in pre)
    b, _, _, cl = shapes[-1]
    vr = _vol_ratio(candles, t, p.volume_lookback)
    strong = b >= p.breakout_body_pct and vr >= p.breakout_volume
    brk_up = candles[t].close > phi and strong and cl >= 0.5 and (phi - plo) / atr <= p.range_max_ranges
    brk_dn = candles[t].close < plo and strong and cl <= 0.5 and (phi - plo) / atr <= p.range_max_ranges

    info = dict(hi=hi, lo=lo, rpos=rpos, cpos=cpos, pct=pct, eff=eff, width_r=width_r, brk=None)
    fading = body_before > 0 and body_recent <= p.fade_ratio * body_before
    if dn_trend or brk_dn:
        # Faster than the rally: drop per candle from the window's top vs climb per candle into it.
        top = max(range(t - w + 1, t + 1), key=lambda i: candles[i].close)
        fall = (candles[top].close - candles[t].close) / max(1, t - top)
        start = max(0, top - w)
        base = min(range(start, top + 1), key=lambda i: candles[i].close)
        rise = (candles[top].close - candles[base].close) / max(1, top - base)
        reds = [s[0] for s, c in zip(shapes, seg) if c.close < c.open]
        info["brk"] = "down" if brk_dn and not dn_trend else None
        return "markdown", [
            PhaseCheck(key="move", met=dn_trend, detail=f"Down {_pct(pct)} in {w} candles, {eff:.0%} efficient." if dn_trend else f"Closed below the range low {plo:,.2f} on a big candle."),
            PhaseCheck(key="structure", met=trend == "bearish", detail="Lower highs and lower lows." if trend == "bearish" else f"Structure still {trend or 'unclear'}."),
            PhaseCheck(key="bodies", met=_avg(reds) >= p.large_body_pct, detail=f"Red candles {_avg(reds):.0%} body."),
            PhaseCheck(key="speed", met=fall > rise > 0 or (fall > 0 and rise <= 0), detail="Falling faster than it rose." if fall > rise else "Falling slower than it rose."),
        ], info
    if up_trend or brk_up:
        info["brk"] = "up" if brk_up and not up_trend else None
        top_stall = up_trend and fading and wick >= p.wick_share and cpos >= p.low_half_pct
        if top_stall:
            return "distribution", _distribution_checks(eff, p, cpos, fading, body_recent, body_before, wick, upv, dnv, True), info
        greens = [s[0] for s, c in zip(shapes, seg) if c.close > c.open]
        return "markup", [
            PhaseCheck(key="move", met=up_trend, detail=f"Up {_pct(pct)} in {w} candles, {eff:.0%} efficient." if up_trend else f"Closed above the range high {phi:,.2f} on a big candle."),
            PhaseCheck(key="structure", met=trend == "bullish", detail="Higher highs and higher lows." if trend == "bullish" else f"Structure still {trend or 'unclear'}."),
            PhaseCheck(key="bodies", met=_avg(greens) >= p.large_body_pct, detail=f"Green candles {_avg(greens):.0%} body."),
            PhaseCheck(key="volume", met=upv >= dnv, detail="Volume heavier on up candles." if upv >= dnv else "Volume heavier on down candles."),
        ], info
    # Sideways: low in the bigger range = accumulation, high = distribution.
    if cpos < p.low_half_pct:
        absorbed = lower >= upper or (dnv > 0 and upv > dnv)
        return "accumulation", [
            PhaseCheck(key="sideways", met=eff < p.trend_efficiency, detail=f"Sideways: {eff:.0%} efficient over {w} candles."),
            PhaseCheck(key="tight", met=width_r <= p.range_max_ranges, detail=f"Range {lo:,.2f}–{hi:,.2f}, {width_r:.1f} average candles tall."),
            PhaseCheck(key="low", met=True, detail=f"Low in the bigger range ({cpos:.0f}%)."),
            PhaseCheck(key="absorbed", met=absorbed, detail="Dips are bought: long lower wicks or lighter volume on down candles." if absorbed
                       else "No sign yet of buying on dips."),
        ], info
    return "distribution", _distribution_checks(eff, p, cpos, fading, body_recent, body_before, wick, upv, dnv, False, width_r), info


def _distribution_checks(eff, p, cpos, fading, body_recent, body_before, wick, upv, dnv, stalling_trend, width_r=None) -> list[PhaseCheck]:
    messy = dnv > 0 and dnv >= upv
    return [
        PhaseCheck(key="stalling", met=stalling_trend or eff < p.trend_efficiency,
                   detail="Still rising but losing push." if stalling_trend else f"Sideways at the top: {eff:.0%} efficient."),
        PhaseCheck(key="high", met=cpos >= p.low_half_pct, detail=f"High in the bigger range ({cpos:.0f}%)."),
        PhaseCheck(key="bodies", met=fading, detail=f"Bodies shrinking ({body_recent:.0%} vs {body_before:.0%})." if fading else "Bodies not shrinking."),
        PhaseCheck(key="wicks", met=wick >= p.wick_share, detail=f"Wicks {wick:.0%} of the ranges."),
        PhaseCheck(key="volume", met=messy, detail="Heavy volume on down candles." if messy else "Volume still heavier on up candles."),
    ]


REASON = {
    "accumulation": lambda r, m: (f"Sideways {r['lo']:,.2f}–{r['hi']:,.2f} near the low of the bigger range"
                                   + ("; dips are being bought." if m.get("absorbed") else "; no buying on dips yet.")),
    "markup": lambda r, m: ("Broke out of the range on a big, high-volume candle." if r["brk"] == "up" else
                            f"Rising {_pct(r['pct'])}" + (" with higher highs and lows" if m.get("structure") else "")
                            + (" on strong candles" if m.get("bodies") else "") + (" and rising volume" if m.get("volume") else "") + "."),
    "distribution": lambda r, m: ("Stalling near the top" + (f" {r['lo']:,.2f}–{r['hi']:,.2f}" if not m.get("stalling_trend") else "")
                                  + ": " + (", ".join(x for x, k in (("smaller bodies", "bodies"), ("longer wicks", "wicks"), ("sellers heavier on volume", "volume")) if m.get(k))
                                            or "momentum fading") + "."),
    "markdown": lambda r, m: ("Broke down out of the range on a big, high-volume candle." if r["brk"] == "down" else
                              f"Falling {_pct(r['pct'])}" + (", faster than the rally" if m.get("speed") else "")
                              + ("; lower highs and lows" if m.get("structure") else "") + "."),
}


def _read(candles: list[Candle], t: int, interval: str, p: PhaseParams, trend: str | None):
    w = p.resolved_window(interval)
    if t < w:
        return None
    return _classify(candles, t, w, p.resolved_context(interval), p, trend)


def phase_read(candles: list[Candle], interval: str, trend_by_bar: list[str] | None, p: PhaseParams | None = None) -> PhaseRead | None:
    """The phase of the last candle, how long it has held and the plain reason."""
    p = p or PhaseParams()
    t = len(candles) - 1
    tb = trend_by_bar or []
    got = _read(candles, t, interval, p, tb[t] if t < len(tb) else None)
    if got is None:
        return None
    phase, checks, info = got
    n = 1
    for j in range(t - 1, max(p.resolved_window(interval), t - HISTORY_BARS) - 1, -1):
        g = _read(candles, j, interval, p, tb[j] if j < len(tb) else None)
        if g is None or g[0] != phase:
            break
        n += 1
    met = {c.key: c.met for c in checks}
    met["stalling_trend"] = phase == "distribution" and checks[0].detail.startswith("Still rising")
    hits = sum(c.met for c in checks)
    return PhaseRead(interval=interval, phase=phase, confidence="clear" if hits >= len(checks) - 1 else "early", candles=n,
                     since=candles[t - n + 1].ts, reason=REASON[phase](info, met), checks=checks,
                     range_high=round(info["hi"], 2), range_low=round(info["lo"], 2),
                     range_pos=round(info["rpos"], 1), context_pos=round(info["cpos"], 1))


def aggression_read(candles: list[Candle], p: PhaseParams | None = None) -> Aggression | None:
    """Which side is acting with urgency: buyers paying up (big body, close near the high, high volume) or sellers
    hitting bids (the mirror). Score = average of (close location × 2 − 1) × body share × volume ratio (capped at 3)."""
    p = p or PhaseParams()
    n = min(p.aggression_window, len(candles) - 1)
    if n < 3:
        return None
    buy = sell = 0
    score = 0.0
    for t in range(len(candles) - n, len(candles)):
        b, _, _, cl = _shape(candles[t])
        vr = _vol_ratio(candles, t, p.volume_lookback)
        score += (cl * 2 - 1) * b * min(vr, 3.0)
        if b >= p.aggression_body_pct and vr >= p.aggression_volume:
            if candles[t].close > candles[t].open and cl >= 1 - p.aggression_close_pct:
                buy += 1
            elif candles[t].close < candles[t].open and cl <= p.aggression_close_pct:
                sell += 1
    score = round(score / n, 3)
    if score >= p.aggression_score and buy > sell:
        side, why = "buyers", f"Buyers paying up: {buy} of the last {n} candles closed near the high on big bodies and above-average volume."
    elif score <= -p.aggression_score and sell > buy:
        side, why = "sellers", f"Sellers hitting bids: {sell} of the last {n} candles closed near the low on big bodies and above-average volume."
    else:
        side, why = "none", f"Neither side is pushing: {buy} urgent buying and {sell} urgent selling candles in the last {n}."
    return Aggression(side=side, score=score, buyer_candles=buy, seller_candles=sell, window=n, reason=why)


def analyze_phase(candles: list[Candle], interval: str, trend_by_bar: list[str], p: PhaseParams | None = None,
                  higher: tuple[str, list[Candle], list[str]] | None = None) -> PhaseResult:
    """`higher` = (interval, candles, trend_by_bar) of the next timeframe up, when there is one."""
    p = p or PhaseParams()
    cur = phase_read(candles, interval, trend_by_bar, p)
    hi = phase_read(higher[1], higher[0], higher[2], p) if higher and higher[1] else None
    agg = aggression_read(candles, p)
    block = None
    # The swing call reads the Daily (or the chart's own timeframe) and the Weekly above it.
    if hi is not None and hi.interval == "1w" and hi.phase == "markdown" and p.block_weekly_markdown:
        block = f"Weekly in markdown: {hi.reason[0].lower()}{hi.reason[1:]}"
    elif cur is not None and ((cur.phase == "distribution" and cur.confidence == "clear" and p.block_distribution)
                              or (cur.phase == "markdown" and p.block_markdown)):
        block = f"{TF_WORD.get(interval, interval)} in {cur.phase}: {cur.reason[0].lower()}{cur.reason[1:]}"
    basing = (cur is not None and cur.phase == "accumulation" and cur.range_pos <= p.basing_low_pct
              and not (hi is not None and hi.phase == "markdown"))
    return PhaseResult(current=cur, higher=hi, aggression=agg, buy_block=block, basing=basing)
