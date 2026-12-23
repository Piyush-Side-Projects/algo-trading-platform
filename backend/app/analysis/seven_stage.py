"""The 7-stage entry model: one strict order of operations, each stage a hard filter.

Stages, evaluated for every liquidity sweep in order; the first failure stops the evaluation and is reported:
1. Bias: structure direction, premium / discount and the untouched draw on liquidity must all agree
   (`bias_votes` 3 of 3; higher timeframe = Weekly for a Daily chart, Daily for 4H). Unclear = no trade.
2. Levels: the few levels that matter (previous period high / low, period open, accumulation range, nearby FVG / OB).
   Pass with at least `min_levels`; never more than `max_levels` shown (keep it minimal).
3. Time: the London / New York rule does not exist on NSE. Daily / 4H candles span the session, so the stage
   passes with a note; on 1H and below the trigger candle must avoid the first / last `edge_minutes` of the session.
   Event days (results, RBI, budget) are checked by the risk gate.
4. Trap: the sweep is against the bias (sell-side sweep for a bullish bias), takes external liquidity (a previous
   day / week / month level, equal lows / highs or a real swing, not a minor internal one), and closes back inside. A sweep is a reason to pay attention, not to enter.
5. Confirmation: displacement in the bias direction, a CHoCH / BOS of the last minor swing and an FVG left behind
   (the OTE qualifying leg plus an FVG inside the leg). Internal structure stands in for 15m / 5m (4H on Daily).
6. Entry: the OTE (62–79%, 70.5%) of that leg overlaps an FVG or order block and sits on the right side of the period
   open; price must actually reach it (no chase).
7. Risk & management: stop beyond the sweep extreme + buffer, T1 at the leg's extreme (half off, stop to breakeven),
   final at the best ranked untaken external liquidity (see range_liquidity); at least `min_rr` to the final target.

The rollout plan (backtest 50 passing setups in R, freeze the rules, start live at reduced risk) is supported by
`rollout_backtest` and `rules_version`. Trades are made by hand on Kite.
"""
from __future__ import annotations

import hashlib
import json
from datetime import timedelta, timezone

from pydantic import BaseModel, Field

from app.analysis.ote import OteParams, OteSetup, RuleTweaks
from app.analysis.premium_discount import half_of, location_at
from app.analysis.range_liquidity import LiqLevel, LiquidityRankParams, RankedLevel, build_levels, swept_scope
from app.core.models import Candle

IST = timezone(timedelta(hours=5, minutes=30))
STAGES = ["bias", "levels", "time", "trap", "confirmation", "entry", "risk"]
STAGE_TITLE = {"bias": "1. Bias", "levels": "2. Levels", "time": "3. Time", "trap": "4. The trap", "confirmation": "5. Confirmation",
               "entry": "6. Entry", "risk": "7. Risk & management"}
BLOCKER = {
    "bias": "Unclear higher-timeframe bias: sit on your hands.",
    "levels": "No clear levels mapped: nothing to trade against.",
    "time": "Trigger outside the allowed window (or before major news).",
    "trap": "No sweep of external liquidity against the bias that closed back inside: nothing has trapped anyone yet.",
    "confirmation": "Sweep with no displacement / CHoCH / FVG: the market hasn't turned.",
    "entry": "Price never reached the OTE zone, or the zone has no FVG / OB / right side of the open: missed, don't chase.",
    "risk": "Reward to the final target is under the minimum: skip it.",
}


class StageParams(BaseModel):
    bias_votes: int = Field(3, ge=2, le=3, description="Stage 1: reads that must agree (structure, premium / discount, draw on liquidity). Typical: all three.")
    min_levels: int = Field(2, ge=1, le=6, description="Stage 2: marked levels needed before trading.")
    max_levels: int = Field(6, ge=2, le=20, description="Stage 2: most levels kept (keep it minimal, not 20 lines).")
    edge_minutes: int = Field(15, ge=0, le=120, description="Stage 3 (1H and below only): skip triggers this close to the NSE open or close.")
    require_open_side: int = Field(1, ge=0, le=1, description="Stage 6: 1 = the OTE must be on the right side of the period open when one is known.")
    min_rr: float = Field(2.0, ge=0.5, le=20, description="Stage 7: reward to the final target, at least (typical: 1:2).")
    backtest_setups: int = Field(50, ge=5, le=500, description="Rollout: setups passing all 7 stages to collect before judging the model.")


class StageResult(BaseModel):
    stage: str
    title: str
    status: str  # "pass" | "fail" | "skipped" (after an earlier failure)
    detail: str


class StageSetup(BaseModel):
    id: int
    sweep_index: int
    direction: str  # the bias direction the setup trades
    stages: list[StageResult]
    passed: int  # stages passed in a row from stage 1
    first_failed: str | None
    blocker: str | None
    bias_missing: str | None = None  # what kept the bias from being bullish, see stage_bias
    levels: list[dict]
    ote_id: int | None = None
    entry_index: int | None = None
    entry: float | None = None
    limit_entry: float | None = None  # the 70.5% line: where a limit buy waits before the fill
    zone: list[float] | None = None  # OTE buy zone [bottom, top]
    ote_state: str | None = None  # "waiting" | "entry" | "missed" | ...
    plan_ready: bool = False  # stages 1-5 passed, the zone qualifies and R:R holds: a limit order can be placed now
    stop: float | None = None
    t1: float | None = None
    final: float | None = None
    final_tag: str | None = None  # "PWH + EQH×2"
    final_why: str | None = None  # the ranked reads behind the final target
    final_scope: str | None = None  # "external" | "internal"
    steps: list[RankedLevel] = []  # stepping stones between T1 and the final target
    swept_tag: str | None = None  # what the trap took: "PWL", "EQL×2", "Swing low", "minor low"
    swept_scope: str | None = None  # "external" | "internal"
    r_t1: float | None = None
    r_final: float | None = None
    outcome: str | None = None
    result_r: float | None = None
    cash_note: str | None = None
    note: str = ""


class RolloutStats(BaseModel):
    setups: int  # passing all 7 with a result
    target: int
    wins: int
    losses: int
    scratches: int
    win_rate: float | None
    expectancy_r: float | None
    total_r: float
    max_drawdown_r: float
    ready: bool  # enough setups to judge
    note: str


class StageModelResult(BaseModel):
    setups: list[StageSetup]
    current: StageSetup | None
    stage_counts: dict[str, int]  # how many setups stopped at each stage
    rollout: RolloutStats
    rules_version: str




def stage_bias(k: int, candles: list[Candle], external, trend_at, pd_ranges, eq_pct: float, pools, votes_needed: int,
               trend_only: bool = False) -> tuple[str, list[str], str | None]:
    """Stage 1 as of the candle before the sweep: higher-timeframe structure, premium / discount of that close, and an
    untouched draw on liquidity (a pool still waiting beyond price in that direction). All must agree.
    Returns (bias, the reads, what kept it from being bullish: "down" | "flat" | "range" | "half" | "draw" | None)."""
    j = k - 1
    votes, why = [], []
    ht = (trend_at(candles[j].ts) if trend_at else None) or external.trend_by_bar[j]
    if ht in ("bullish", "bearish"):
        votes.append(ht)
        why.append(f"structure {ht}")
    else:
        why.append("structure ranging")
    rng = location_at(candles, pd_ranges, j, eq_pct) if pd_ranges else None
    if rng:
        pos, half = half_of(candles[j].close, rng.low, rng.high, eq_pct)
        if half in ("discount", "premium"):
            votes.append("bullish" if half == "discount" else "bearish")
            why.append(f"price in {half} ({pos:.0f}%)")
    else:
        why.append("no premium / discount range")
    px = candles[j].close
    live = [pl for pl in pools if pl.status != "merged" and pl.start_index <= j and (pl.end_index is None or pl.end_index > k)]
    if ht in ("bullish", "bearish"):
        side = "buy_side" if ht == "bullish" else "sell_side"
        draw = [pl for pl in live if pl.side == side and ((pl.level > px) if ht == "bullish" else (pl.level < px))]
        if draw:
            pl = min(draw, key=lambda q: abs(q.level - px))
            votes.append(ht)
            why.append(f"untouched draw on liquidity {pl.level:,.2f}")
        else:
            why.append("no untouched liquidity to draw price")
    missing = ("down" if ht == "bearish" else "flat" if ht != "bullish" else None if trend_only else "range" if not rng
               else "half" if half != "discount" else "draw" if not draw else None)
    if trend_only:
        return (ht if ht in ("bullish", "bearish") else "none"), why, missing
    for d in ("bullish", "bearish"):
        if votes.count(d) >= votes_needed and votes.count(d) == len(votes):
            return d, why, missing
    return "none", why, missing


def rules_version(*params: BaseModel) -> str:
    """Short stamp of every rule value: any tweak gives a new version."""
    blob = json.dumps([p.model_dump() for p in params], sort_keys=True, default=str)
    return hashlib.sha1(blob.encode()).hexdigest()[:8]


def rollout_backtest(results: list[float], target: int = 50) -> RolloutStats:
    rs = results[:target]
    n = len(rs)
    wins, losses = sum(1 for r in rs if r > 0), sum(1 for r in rs if r < 0)
    eq = peak = dd = 0.0
    for r in rs:
        eq += r
        peak = max(peak, eq)
        dd = max(dd, peak - eq)
    exp = round(sum(rs) / n, 3) if n else None
    ready = n >= target
    note = (f"{n} of {target} setups: " + ("enough to judge the model." if ready else "keep collecting before judging or changing anything."))
    return RolloutStats(setups=n, target=target, wins=wins, losses=losses, scratches=n - wins - losses,
                        win_rate=round(wins / n * 100, 1) if n else None, expectancy_r=exp, total_r=round(sum(rs), 2),
                        max_drawdown_r=round(dd, 2), ready=ready, note=note)


def analyze_stages(candles: list[Candle], interval_minutes: int, external, liquidity, fvgs, order_blocks, trend_at,
                   pd_ranges, eq_pct: float, amd_periods: list | None, ote_setups: list[OteSetup],
                   p: StageParams | None = None, ote_params: OteParams | None = None, levels: list[LiqLevel] | None = None,
                   rank: LiquidityRankParams | None = None, book: BaseModel | None = None,
                   tweaks: RuleTweaks | None = None) -> StageModelResult:
    p, tw = p or StageParams(), tweaks or RuleTweaks()
    rank = rank or LiquidityRankParams()
    version = rules_version(p, ote_params or OteParams(), rank, *([book] if book is not None else []))
    if levels is None:
        levels = build_levels(candles, None, liquidity.pools, fvgs)
    by_sweep = {o.sweep_index: o for o in ote_setups}
    out: list[StageSetup] = []
    for sw in liquidity.sweeps:
        k = sw.index
        if k < 1:
            continue
        res: dict[str, tuple[bool, str]] = {}
        # Stage 1: bias at the sweep candle's open, all three reads (structure, premium/discount, draw on liquidity).
        bias, why, missing = stage_bias(k, candles, external, trend_at, pd_ranges, eq_pct, liquidity.pools, p.bias_votes, tw.trend_only)
        d = bias if bias != "none" else sw.direction
        bull = d == "bullish"
        res["bias"] = (bias != "none", f"{bias}: " + "; ".join(why) if bias != "none" else "Reads disagree (" + "; ".join(why) + ").")
        # Stage 2: levels known before the sweep.
        per = next((a for a in (amd_periods or []) if a.start_index <= k <= a.end_index), None)
        prev = next((a for a in reversed(amd_periods or []) if a.end_index < (per.start_index if per else k)), None)
        lv: list[dict] = []
        if prev is not None:
            seg = candles[prev.start_index:prev.end_index + 1]
            lv += [{"name": "previous period high", "price": max(x.high for x in seg)}, {"name": "previous period low", "price": min(x.low for x in seg)}]
        if per is not None:
            lv.append({"name": "period open", "price": per.open})
            if per.accum_end < k:
                lv += [{"name": "accumulation high", "price": per.accum_high}, {"name": "accumulation low", "price": per.accum_low}]
        lv.append({"name": "swept level", "price": sw.level})
        px = candles[k].close
        near = sorted([g for g in fvgs if g.known_index < k], key=lambda g: abs((g.top + g.bottom) / 2 - px))[:1]
        lv += [{"name": f"{g.direction} FVG", "price": round((g.top + g.bottom) / 2, 2)} for g in near]
        lv = lv[:p.max_levels]
        res["levels"] = (len(lv) >= p.min_levels, f"{len(lv)} level(s): " + ", ".join(f"{x['name']} {x['price']:,.2f}" for x in lv) + ".")
        # Stage 3: time.
        if interval_minutes >= 240:
            res["time"] = (True, "Swing chart (4H / Daily): the candle spans the session; event days are checked by the risk gate.")
        else:
            t = candles[k].ts.astimezone(IST)
            mins = t.hour * 60 + t.minute
            ok = 9 * 60 + 15 + p.edge_minutes <= mins <= 15 * 60 + 30 - p.edge_minutes - interval_minutes
            res["time"] = (ok, f"Trigger at {t:%H:%M} IST" + ("" if ok else f": within {p.edge_minutes} min of the open / close, thin."))
        # Stage 4: the trap. It must take external liquidity: a minor internal sweep is inducement, not the main sweep.
        against = sw.direction == d  # a bullish setup needs a sell-side sweep (whose direction reads "bullish")
        inside = sw.status != "broke_through"
        scope, tag = swept_scope(levels, sw, liquidity.pools)
        took_ext = scope == "external" or not rank.trap_external
        what = f" ({tag})" if tag else ""
        res["trap"] = (against and inside and took_ext, (
            f"Swept {'below' if bull else 'above'} {sw.level:,.2f}{what} to {sw.extreme:,.2f} and closed back inside." if against and inside and took_ext
            else "Sweep was with the bias, not a trap against it." if not against else "Price broke through and stayed: not a trap." if not inside
            else f"Swept only a minor internal {'low' if bull else 'high'} {sw.level:,.2f}: inducement, wait for external liquidity."))
        # Stage 5: confirmation (qualifying leg + FVG inside it).
        o = by_sweep.get(k)
        fvg = next((g for g in fvgs if o and g.direction == d and o.origin_index <= g.index <= o.end_index), None) if o else None
        ok5 = o is not None and o.direction == d and fvg is not None
        res["confirmation"] = (ok5, (f"{o.break_kind} after displacement ({o.leg_ranges} avg ranges), FVG {fvg.bottom:,.2f}–{fvg.top:,.2f}." if ok5
                                     else "No displacement + CHoCH / BOS after the sweep." if o is None else "No FVG left by the displacement."))
        # Stage 6: entry in the OTE with an FVG / OB and the right side of the open.
        if o is not None:
            f = {x.key: x.met for x in o.factors}
            zone_ok = bool(f.get("fvg") or f.get("order_block"))
            open_ok = not (p.require_open_side and f.get("period_open") is False)
            reached = o.state == "entry"
            ok6 = zone_ok and open_ok and reached
            why6 = (f"Filled {o.entry:,.2f} in the OTE ({o.entry_mode})." if ok6 else
                    "No FVG / OB inside the OTE zone." if not zone_ok else "OTE on the wrong side of the period open." if not open_ok
                    else f"Price didn't fill in the zone ({o.state}).")
        else:
            zone_ok = open_ok = False
            ok6, why6 = False, "No leg, no OTE."
        res["entry"] = (ok6, why6)
        # Stage 7: risk.
        r = o.r_final if o is not None and o.r_final is not None else (o.r_t1 if o else None)
        ok7 = o is not None and r is not None and r >= p.min_rr
        res["risk"] = (ok7, (f"Stop {o.stop:,.2f} beyond the sweep, T1 {o.t1:,.2f} ({o.r_t1}R), final {o.final if o.final is not None else '–'} ({r}R)." if o is not None
                             else "No trade to size."))
        stages, failed = [], None
        for s in STAGES:
            ok, detail = res[s]
            if failed:
                stages.append(StageResult(stage=s, title=STAGE_TITLE[s], status="skipped", detail="Not checked: an earlier stage failed."))
            else:
                stages.append(StageResult(stage=s, title=STAGE_TITLE[s], status="pass" if ok else "fail", detail=detail))
                if not ok:
                    failed = s
        passed = sum(1 for s in stages if s.status == "pass")
        st = StageSetup(id=len(out) + 1, sweep_index=k, direction=d, stages=stages, passed=passed, first_failed=failed,
                        blocker=BLOCKER.get(failed) if failed else None, levels=lv, swept_tag=tag or None, swept_scope=scope,
                        bias_missing=missing)
        st.cash_note = None if bull else "Cash delivery can't short: a bearish 7-stage setup is a reason to take profits or not buy."
        if o is not None:
            st.ote_id = o.id
            st.stop, st.t1, st.final, st.r_t1, st.r_final = o.stop, o.t1, o.final, o.r_t1, o.r_final
            st.final_tag, st.final_why, st.final_scope, st.steps = o.final_tag, o.final_source, o.final_scope, o.steps
            st.limit_entry, st.zone, st.ote_state = o.limit_entry, list(o.zone), o.state
            # Waiting for the pullback: everything but the fill is known, so the limit order can go in now.
            st.plan_ready = (o.state == "waiting" and failed == "entry" and zone_ok and open_ok
                             and r is not None and r >= p.min_rr)
            if o.state == "entry":
                st.entry_index, st.entry = o.entry_index, o.entry
        if failed is None and o is not None:
            st.outcome, st.result_r = o.outcome, o.result_r
            st.note = f"All 7 stages passed. {o.note}"
        else:
            st.note = f"Stopped at {STAGE_TITLE[failed]}: {res[failed][1]}"
        out.append(st)
    counts = {s: sum(1 for x in out if x.first_failed == s) for s in STAGES}
    counts["all_passed"] = sum(1 for x in out if x.first_failed is None)
    results = [x.result_r for x in out if x.first_failed is None and x.result_r is not None]
    cur = out[-1] if out else None
    if tw.keep_setup:  # the newest buy setup that is still good, whatever was swept after it
        cur = next((x for x in reversed(out) if x.direction == "bullish" and x.sweep_index >= len(candles) - 20 and x.stop is not None
                    and candles[-1].close > x.stop and (x.plan_ready or (x.first_failed is None and x.outcome == "open"))), cur)
    return StageModelResult(setups=out, current=cur, stage_counts=counts, rollout=rollout_backtest(results, p.backtest_setups),
                            rules_version=version)


