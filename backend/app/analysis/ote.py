"""Optimal Trade Entry: the 62–79% retracement of a qualifying displacement leg, 70.5% the sweet spot.

The rules, adapted to a swing trader on NSE (Daily / 4H, delivery, long only for execution):

1. Only a qualifying leg gets a Fibonacci: a liquidity sweep at its origin, displacement away from it (a big-bodied
   candle and a leg of at least `displacement_ranges` average candle ranges) and a break of structure (BOS or CHoCH)
   in the same direction. All three, or no fib.
2. Drawn wick to wick: from the sweep extreme (origin) to the leg's extreme (the high of a bullish leg, confirmed
   once `end_confirm` candles fail to make a new high). Levels 50 / 62 / 70.5 / 79 %.
3. Bias filter: the leg must point with the higher-timeframe trend. A leg against it is shown but not traded.
4. Confluence inside the 62–79% zone (each counts once): an FVG the leg left, an order block, and the right side of
   the period open (buys below the week / day open). The forex "active session" factor does not
   exist on NSE swing charts, so it is off (n/a). The zone itself is not counted as a factor.
5. Entry: `limit` = a buy limit at 70.5%; `confirm` = once price trades into the zone, the first internal CHoCH / BOS
   in the leg's direction (the lower-timeframe confirmation; internal structure on the same chart stands in for 4H
   on Daily). The plan picks one; the other is still reported.
6. Stop beyond the origin (sweep extreme) plus `stop_buffer_pct`, never at 79%. T1 = the leg's extreme (take
   `partial_pct` and move the stop to breakeven); final target = the next untaken liquidity pool beyond it.
   R is given for both.
7. Price that reverses from a shallow 38–50% pullback and makes a new extreme is ignored (no chase); price that trades
   through the origin before the entry invalidates the leg.
"""
from __future__ import annotations

from pydantic import BaseModel, Field

from app.analysis.fvg import Fvg
from app.analysis.level_book import BookParams
from app.analysis.liquidity import LiquidityResult
from app.analysis.orderblocks import OrderBlock
from app.analysis.range_liquidity import LiqLevel, LiquidityRankParams, RankedLevel, build_levels, rank_targets
from app.analysis.structure import StructureResult
from app.analysis.volume import VolumeParams
from app.core.models import Candle

class OteParams(BaseModel):
    zone_low_pct: float = Field(62, ge=38, le=90, description="Start of the OTE zone (% retracement of the leg).")
    sweet_spot_pct: float = Field(70.5, ge=40, le=95, description="The sweet spot: where the limit entry sits.")
    zone_high_pct: float = Field(79, ge=50, le=99, description="Deep end of the OTE zone. The stop never goes here, it goes beyond the origin.")
    shallow_pct: float = Field(50, ge=0, le=70, description="A reversal from this shallow a pullback (or less) is ignored: no chase.")
    leg_max_candles: int = Field(10, ge=2, le=40, description="The break of structure must come within this many candles after the sweep.")
    displacement_ranges: float = Field(2.0, ge=0.5, le=20, description="Leg size (origin to extreme) in average candle ranges, at least.")
    body_ratio: float = Field(1.0, ge=0, le=10, description="At least one candle in the leg with a body of this many average ranges (displacement).")
    end_confirm: int = Field(2, ge=1, le=10, description="The leg's extreme is confirmed when this many candles fail to make a new extreme.")
    entry_window: int = Field(15, ge=1, le=60, description="Candles after the leg in which price must reach the zone, else the move is missed.")
    entry_confirm: int = Field(0, ge=0, le=1, description="Entry method: 0 = limit at 70.5%; 1 = wait for an internal (lower-timeframe) CHoCH / BOS inside the zone.")
    stop_buffer_pct: float = Field(0.1, ge=0, le=3, description="Stop this % beyond the origin (sweep extreme).")
    partial_pct: float = Field(50, ge=0, le=100, description="Share closed at T1 (the leg's extreme); the stop then moves to breakeven.")
    min_rr: float = Field(2.0, ge=0.5, le=20, description="Final target R needed for the setup to count (at least 1:2).")
    min_factors: int = Field(2, ge=0, le=3, description="Confluence factors inside the zone (FVG, order block, period open) for a high-probability setup.")
    bias_filter: int = Field(1, ge=0, le=1, description="1 = a leg against the higher-timeframe trend is not traded.")
    avg_lookback: int = Field(20, ge=5, le=100, description="Candles for the average candle range.")


class RuleTweaks(BaseModel):
    """Switches the strategy test compares (app/backtest/rules.py). All off = the live rules; live calls never set them,
    so they are not part of the rules version."""
    keep_setup: bool = False  # a newer sweep doesn't cancel a setup that is still good, and a later, stronger break counts
    trend_only: bool = False  # stage 1 reads only the higher-timeframe trend


class OteFactor(BaseModel):
    key: str  # "fvg" | "order_block" | "period_open" | "session"
    met: bool | None  # None = not applicable
    detail: str


class OteSetup(BaseModel):
    id: int
    direction: str  # "bullish" | "bearish"
    sweep_index: int
    origin_index: int
    origin: float  # sweep extreme (wick)
    break_index: int
    break_kind: str  # "BOS" | "CHoCH"
    end_index: int
    extreme: float  # leg high (bullish) / low (bearish)
    known_index: int
    leg_ranges: float
    levels: dict[str, float]  # "50" / "62" / "70.5" / "79"
    zone: list[float]  # [bottom, top]
    bias: str  # "aligned" | "against" | "unclear"
    htf_trend: str | None
    factors: list[OteFactor]
    factor_count: int
    quality: str  # "high" | "thin"
    deepest_pct: float | None = None  # deepest retracement reached before entry / miss
    state: str  # "forming" | "waiting" | "entry" | "missed" | "shallow" | "invalidated" | "against_bias"
    entry_mode: str
    limit_entry: float
    zone_index: int | None = None  # first candle into the zone
    entry_index: int | None = None
    entry: float | None = None
    stop: float
    t1: float
    final: float | None = None
    final_source: str | None = None  # why this level: the ranked reads behind it
    final_tag: str | None = None  # short chart label: "PWH + EQH×2"
    final_scope: str | None = None  # "external" | "internal" (fallback when no external level is left)
    steps: list[RankedLevel] = []  # stepping stones between T1 and the final target: partials / stop moves only
    r_t1: float | None = None
    r_final: float | None = None
    meets_rr: bool = False
    outcome: str = "open"  # "open" | "t1_then_be" | "final" | "stopped" | "t1_open"
    outcome_index: int | None = None
    result_r: float | None = None
    cash_note: str | None = None
    note: str = ""


class OteResult(BaseModel):
    setups: list[OteSetup]
    current: OteSetup | None


def _avg_range(candles: list[Candle], i: int, n: int) -> float:
    w = candles[max(0, i - n):i] or candles[:1]
    return sum(c.high - c.low for c in w) / len(w) or 1e-9


def _level(origin: float, extreme: float, pct: float) -> float:
    """Price at `pct` % retracement of the leg origin → extreme (works for both directions)."""
    return round(extreme - (extreme - origin) * pct / 100, 2)


def _retrace_pct(origin: float, extreme: float, px: float) -> float:
    span = extreme - origin
    return (extreme - px) / span * 100 if span else 0.0


def _leg(candles: list[Candle], o: int, brk: int, bull: bool, p: OteParams) -> tuple[float, int, float, int, float] | None:
    """(origin, its candle, extreme, its candle, size in average ranges) of the leg from sweep `o` through break `brk`,
    or None without displacement."""
    n = len(candles)
    # Origin: the sweep extreme (or a deeper wick before the break, so the fib is always wick to wick).
    seg = candles[o:brk + 1]
    origin = min(x.low for x in seg) if bull else max(x.high for x in seg)
    oi = o + [x.low if bull else x.high for x in seg].index(origin)
    # Leg extreme: keep extending while new extremes come; confirmed after `end_confirm` candles without one.
    e = brk
    best = candles[e].high if bull else candles[e].low
    for k in range(oi, brk + 1):
        v = candles[k].high if bull else candles[k].low
        if (v > best) if bull else (v < best):
            best, e = v, k
    k = brk + 1
    while k < n and k - e <= p.end_confirm:
        v = candles[k].high if bull else candles[k].low
        if (v > best) if bull else (v < best):
            best, e = v, k
        k += 1
    avg = _avg_range(candles, oi, p.avg_lookback)
    size = abs(best - origin) / avg
    body = max(abs(x.close - x.open) for x in candles[oi:e + 1]) / avg
    if size < p.displacement_ranges or body < p.body_ratio:
        return None  # no displacement: not a qualifying leg
    return origin, oi, best, e, size


def _walk(candles: list[Candle], s: OteSetup, start: int, p: OteParams) -> None:
    """Outcome with the management hook: `partial_pct` off at T1, the rest at breakeven or the final target."""
    bull = s.direction == "bullish"
    part = p.partial_pct / 100 if s.final is not None else 1.0
    t1_hit = False
    for k in range(start, len(candles)):
        x = candles[k]
        stop_px = s.entry if t1_hit else s.stop
        hs = x.low <= stop_px if bull else x.high >= stop_px
        if not t1_hit:
            if hs:
                s.outcome, s.outcome_index, s.result_r = "stopped", k, -1.0
                return
            if (x.high >= s.t1) if bull else (x.low <= s.t1):
                t1_hit = True
                if s.final is None:
                    s.outcome, s.outcome_index, s.result_r = "final", k, s.r_t1
                    return
                s.outcome, s.outcome_index = "t1_open", k
        if t1_hit and s.final is not None:
            if (x.high >= s.final) if bull else (x.low <= s.final):
                s.outcome, s.outcome_index = "final", k
                s.result_r = round(part * s.r_t1 + (1 - part) * s.r_final, 2)
                return
            if k > s.outcome_index and hs:
                s.outcome, s.outcome_index = "t1_then_be", k
                s.result_r = round(part * s.r_t1, 2)
                return


def analyze_ote(candles: list[Candle], external: StructureResult, internal: StructureResult, liquidity: LiquidityResult,
                fvgs: list[Fvg], order_blocks: list[OrderBlock], trend_at=None, amd_periods: list | None = None,
                p: OteParams | None = None, levels: list[LiqLevel] | None = None,
                rank: LiquidityRankParams | None = None, book: BookParams | None = None,
                vp: VolumeParams | None = None, tweaks: RuleTweaks | None = None) -> OteResult:
    p = p or OteParams()
    if levels is None:
        levels = build_levels(candles, None, liquidity.pools, fvgs)
    mode = "confirm" if p.entry_confirm else "limit"
    n = len(candles)
    events = sorted(list(external.events) + list(internal.events), key=lambda ev: ev.index)
    out: list[OteSetup] = []
    used_breaks: dict[int, int] = {}  # break -> the sweep its leg started from
    tw = tweaks or RuleTweaks()
    for sw in liquidity.sweeps:
        d = sw.direction
        bull = d == "bullish"
        o = sw.index
        breaks = [ev for ev in events if ev.direction == d and ev.kind in ("BOS", "CHoCH") and o < ev.index <= o + p.leg_max_candles]
        leg = None
        for brk in (breaks if tw.keep_setup else breaks[:1]):
            start = used_breaks.get(brk.index)
            if start is not None and not tw.keep_setup:
                break
            leg = _leg(candles, o if start is None else start, brk.index, bull, p)
            if leg is not None:
                used_breaks.setdefault(brk.index, o)
                break
        if leg is None:
            continue
        origin, oi, best, e, leg_ranges = leg
        known = e + p.end_confirm
        lv = {"50": _level(origin, best, p.shallow_pct), "62": _level(origin, best, p.zone_low_pct),
              "70.5": _level(origin, best, p.sweet_spot_pct), "79": _level(origin, best, p.zone_high_pct)}
        z_lo, z_hi = sorted((lv["62"], lv["79"]))
        htf = (trend_at(candles[e].ts) if trend_at else None) or external.trend_by_bar[e]
        bias = "aligned" if htf == d else "against" if htf in ("bullish", "bearish") else "unclear"
        # Confluence inside the zone (each framework once).
        g = next((g for g in fvgs if g.direction == d and oi <= g.index <= e and g.bottom <= z_hi and g.top >= z_lo), None)
        ob = next((b for b in order_blocks if b.direction == d and b.valid and oi - 3 <= b.index <= e and b.low <= z_hi and b.high >= z_lo), None)
        per = next((a for a in (amd_periods or []) if a.start_index <= e <= a.end_index), None)
        factors = [
            OteFactor(key="fvg", met=g is not None, detail=f"FVG {g.bottom:,.2f}–{g.top:,.2f} inside the zone." if g else "No FVG from the leg inside the zone."),
            OteFactor(key="order_block", met=ob is not None, detail=f"Order block {ob.low:,.2f}–{ob.high:,.2f} inside the zone." if ob else "No valid order block inside the zone."),
        ]
        if per is not None:
            right = lv["70.5"] < per.open if bull else lv["70.5"] > per.open
            factors.append(OteFactor(key="period_open", met=right, detail=(f"70.5% is {'below' if bull else 'above'} the period open {per.open:,.2f}." if right
                                                                            else f"70.5% is on the wrong side of the period open {per.open:,.2f}.")))
        else:
            factors.append(OteFactor(key="period_open", met=None, detail="No week / day open for this leg."))
        factors.append(OteFactor(key="session", met=None, detail="Session timing: not used on NSE swing charts (London / New York don't apply)."))
        count = sum(1 for f in factors if f.met)
        stop = round(origin * (1 - p.stop_buffer_pct / 100) if bull else origin * (1 + p.stop_buffer_pct / 100), 2)
        s = OteSetup(id=len(out) + 1, direction=d, sweep_index=o, origin_index=oi, origin=round(origin, 2), break_index=brk.index,
                     break_kind=brk.kind, end_index=e, extreme=round(best, 2), known_index=known, leg_ranges=round(leg_ranges, 2),
                     levels=lv, zone=[z_lo, z_hi], bias=bias, htf_trend=htf, factors=factors, factor_count=count,
                     quality="high" if count >= p.min_factors else "thin", state="waiting", entry_mode=mode,
                     limit_entry=lv["70.5"], stop=stop, t1=round(best, 2))
        s.cash_note = None if bull else "Cash delivery can't short: a bearish OTE is where to take profits or not buy."
        if known >= n:
            s.state, s.note = "forming", "Leg still extending: wait for its extreme before drawing the fib."
            out.append(s)
            continue
        if p.bias_filter and bias == "against":
            s.state, s.note = "against_bias", f"Leg is {d} but the higher timeframe is {htf}: OTE only with the trend."
            out.append(s)
            continue
        deepest = 0.0
        entry_k = None
        for k in range(e + 1, min(n, e + 1 + p.entry_window)):
            x = candles[k]
            far = x.low if bull else x.high
            deepest = max(deepest, _retrace_pct(origin, best, far))
            if s.zone_index is None and deepest >= p.zone_low_pct:
                s.zone_index = k
            if mode == "limit" and deepest >= p.sweet_spot_pct:
                lim = lv["70.5"]
                fill = min(lim, x.open) if bull else max(lim, x.open)
                entry_k, s.entry = k, round(fill, 2)
                break
            if mode == "confirm" and s.zone_index is not None:
                ev = next((ev for ev in internal.events if ev.direction == d and ev.kind in ("BOS", "CHoCH") and s.zone_index <= ev.index <= k), None)
                if ev is not None and ((x.low > s.stop) if bull else (x.high < s.stop)):
                    entry_k, s.entry = k, round(candles[ev.index].close, 2)
                    break
            if (far <= origin) if bull else (far >= origin):
                s.state = "invalidated"
                break
            if k > known and ((x.high > best) if bull else (x.low < best)):
                s.state = "shallow" if deepest <= p.shallow_pct else "missed"
                break
        s.deepest_pct = round(deepest, 1)
        # Final target: the best ranked untaken external liquidity beyond the leg's extreme; internal levels on the
        # way are stepping stones.
        at = entry_k if entry_k is not None else min(n - 1, e + 1)
        ref = s.entry if s.entry is not None else s.limit_entry
        risk = abs(ref - stop)
        pick = rank_targets(levels, at, d, best, ref, risk or None, rank, candles=candles, book=book, vp=vp)
        if pick.final is not None:
            f = pick.final
            s.final, s.final_tag, s.final_scope, s.final_source, s.steps = f.price, f.tag, f.scope, f.why, pick.steps
        if risk > 0:
            s.r_t1 = round(abs(s.t1 - ref) / risk, 2)
            s.r_final = round(abs(s.final - ref) / risk, 2) if s.final is not None else None
            s.meets_rr = (s.r_final if s.r_final is not None else s.r_t1) >= p.min_rr
        if entry_k is not None:
            s.state, s.entry_index = "entry", entry_k
            _walk(candles, s, entry_k if mode == "limit" else entry_k + 1, p)
            how = "limit at 70.5%" if mode == "limit" else "lower-timeframe CHoCH inside the zone"
            s.note = (f"{'Buy' if bull else 'Sell'} {s.entry:,.2f} ({how}), stop {stop:,.2f} beyond the origin {origin:,.2f}, "
                      f"T1 {s.t1:,.2f} = {s.r_t1}R" + (f", final {s.final:,.2f} ({s.final_tag}) = {s.r_final}R." if s.final is not None else ", no final target found."))
        elif s.state == "invalidated":
            s.note = f"Price traded through the origin {origin:,.2f} before the entry: the leg failed."
        elif s.state == "shallow":
            s.note = f"Reversed after only a {deepest:.0f}% pullback and made a new extreme: not an OTE, don't chase."
        elif s.state == "missed":
            s.note = f"Pulled back {deepest:.0f}% (not to {p.sweet_spot_pct:g}%) and moved on: missed, let it go."
        elif n - 1 >= e + p.entry_window:
            s.state, s.note = "missed", "Price never came back into the zone in time: missed, let it go."
        else:
            s.note = (f"Qualifying leg {origin:,.2f} → {best:,.2f}: wait for price in {z_lo:,.2f}–{z_hi:,.2f} "
                      f"({'limit at ' + format(lv['70.5'], ',.2f') if mode == 'limit' else 'then a CHoCH inside it'}).")
        if s.quality == "thin" and s.state in ("waiting", "entry"):
            s.note += f" Only {count} confluence factor(s) inside the zone: lower probability."
        out.append(s)
    cur = next((s for s in reversed(out) if s.state in ("waiting", "forming")), None)
    return OteResult(setups=out, current=cur)


