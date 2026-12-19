"""The 7-stage entry model (video 31): one strict order of operations, each stage a hard filter.

Stages, evaluated for every liquidity sweep in order; the first failure stops the evaluation and is reported:
1. Bias: structure direction, premium / discount and the untouched draw on liquidity must all agree
   (`bias_votes` 3 of 3; higher timeframe = Weekly for a Daily chart, Daily for 4H). Unclear = no trade.
2. Levels: the few levels that matter (previous period high / low, period open, accumulation range, nearby FVG / OB).
   Pass with at least `min_levels`; never more than `max_levels` shown (keep it minimal).
3. Time: the video's London / New York rule does not exist on NSE. Daily / 4H candles span the session, so the stage
   passes with a note; on 1H and below the trigger candle must avoid the first / last `edge_minutes` of the session.
   Event days (results, RBI, budget) are checked by the risk gate (execution settings, video 27).
4. Trap: the sweep is against the bias (sell-side sweep for a bullish bias), wicks through a marked level and closes
   back inside (not broken through). A sweep is a reason to pay attention, not to enter.
5. Confirmation: displacement in the bias direction, a CHoCH / BOS of the last minor swing and an FVG left behind
   (the video 30 qualifying leg plus an FVG inside the leg). Internal structure stands in for 15m / 5m (4H on Daily).
6. Entry: the OTE (62–79%, 70.5%) of that leg overlaps an FVG or order block and sits on the right side of the period
   open; price must actually reach it (no chase).
7. Risk & management: stop beyond the sweep extreme + buffer, T1 at the leg's extreme (half off, stop to breakeven),
   final at the draw on liquidity; at least `min_rr` to the final target.

The rollout plan (backtest 50 passing setups in R, freeze the rules, start live at reduced risk) is supported by
`rollout_backtest` and `rules_version`; there is no demo-trading step (trades go live on Kite later).
"""
from __future__ import annotations

import hashlib
import json
from datetime import timedelta, timezone

from pydantic import BaseModel, Field

from app.analysis.ote import OteParams, OteSetup
from app.analysis.premium_discount import half_of, location_at
from app.core.models import Candle

IST = timezone(timedelta(hours=5, minutes=30))
STAGES = ["bias", "levels", "time", "trap", "confirmation", "entry", "risk"]
STAGE_TITLE = {"bias": "1. Bias", "levels": "2. Levels", "time": "3. Time", "trap": "4. The trap", "confirmation": "5. Confirmation",
               "entry": "6. Entry", "risk": "7. Risk & management"}
BLOCKER = {
    "bias": "Unclear higher-timeframe bias: sit on your hands.",
    "levels": "No clear levels mapped: nothing to trade against.",
    "time": "Trigger outside the allowed window (or before major news).",
    "trap": "No sweep against the bias that closed back inside: nothing has trapped anyone yet.",
    "confirmation": "Sweep with no displacement / CHoCH / FVG: the market hasn't turned.",
    "entry": "Price never reached the OTE zone, or the zone has no FVG / OB / right side of the open: missed, don't chase.",
    "risk": "Reward to the final target is under the minimum: skip it.",
}


class StageParams(BaseModel):
    bias_votes: int = Field(3, ge=2, le=3, description="Stage 1: reads that must agree (structure, premium / discount, draw on liquidity). Video: all three.")
    min_levels: int = Field(2, ge=1, le=6, description="Stage 2: marked levels needed before trading.")
    max_levels: int = Field(6, ge=2, le=20, description="Stage 2: most levels kept (keep it minimal, not 20 lines).")
    edge_minutes: int = Field(15, ge=0, le=120, description="Stage 3 (1H and below only): skip triggers this close to the NSE open or close.")
    require_open_side: int = Field(1, ge=0, le=1, description="Stage 6: 1 = the OTE must be on the right side of the period open when one is known.")
    min_rr: float = Field(2.0, ge=0.5, le=20, description="Stage 7: reward to the final target, at least (video: 1:2).")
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
    levels: list[dict]
    ote_id: int | None = None
    entry_index: int | None = None
    entry: float | None = None
    stop: float | None = None
    t1: float | None = None
    final: float | None = None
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
    mistakes: list[str]
    rollout_plan: list[str]


MISTAKES = [
    "Skipping stages: trading an FVG or an OTE without a bias and a trap first.",
    "Tweaking the rules after 3 losses: judge the model over 50 setups, not 3.",
    "Forcing setups on slow days: no sweep, no displacement, no trade.",
    "Not journaling each stage checked: you can't tell which stage fails you.",
]
ROLLOUT = [
    "Backtest: collect 50 setups that pass all 7 stages and log each result in R.",
    "Freeze the rules: the rules version is stamped on every plan; the risk gate refuses a changed version until 50 trades have run on the current one.",
    "Go live at 0.5% risk; scale to 1% only once live results match the backtest (no demo step: trades go to Kite).",
]


def stage_bias(k: int, candles: list[Candle], external, trend_at, pd_ranges, eq_pct: float, pools, votes_needed: int) -> tuple[str, list[str]]:
    """Stage 1 as of the candle before the sweep: higher-timeframe structure, premium / discount of that close, and an
    untouched draw on liquidity (a pool still waiting beyond price in that direction). All must agree."""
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
    for d in ("bullish", "bearish"):
        if votes.count(d) >= votes_needed and votes.count(d) == len(votes):
            return d, why
    return "none", why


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
                   p: StageParams | None = None, ote_params: OteParams | None = None) -> StageModelResult:
    p = p or StageParams()
    version = rules_version(p, ote_params or OteParams())
    by_sweep = {o.sweep_index: o for o in ote_setups}
    out: list[StageSetup] = []
    for sw in liquidity.sweeps:
        k = sw.index
        if k < 1:
            continue
        res: dict[str, tuple[bool, str]] = {}
        # Stage 1: bias at the sweep candle's open, all three reads (structure, premium/discount, draw on liquidity).
        bias, why = stage_bias(k, candles, external, trend_at, pd_ranges, eq_pct, liquidity.pools, p.bias_votes)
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
        # Stage 4: the trap.
        against = sw.direction == d  # a bullish setup needs a sell-side sweep (whose direction reads "bullish")
        inside = sw.status != "broke_through"
        res["trap"] = (against and inside, (f"Swept {'below' if bull else 'above'} {sw.level:,.2f} to {sw.extreme:,.2f} and closed back inside." if against and inside
                                            else "Sweep was with the bias, not a trap against it." if not against else "Price broke through and stayed: not a trap."))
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
                        blocker=BLOCKER.get(failed) if failed else None, levels=lv)
        st.cash_note = None if bull else "Cash delivery can't short: a bearish 7-stage setup is a reason to take profits or not buy."
        if o is not None:
            st.ote_id = o.id
            st.stop, st.t1, st.final, st.r_t1, st.r_final = o.stop, o.t1, o.final, o.r_t1, o.r_final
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
    return StageModelResult(setups=out, current=cur, stage_counts=counts, rollout=rollout_backtest(results, p.backtest_setups),
                            rules_version=version, mistakes=MISTAKES, rollout_plan=ROLLOUT)


def seven_stage_example(equity: float = 1_000_000, risk_pct: float = 1.0, max_position_pct: float = 50) -> dict:
    """The video's gold sell, then the same lesson mirrored as an NSE long (delivery can't short), Daily chart, INR.
    Mirror: ₹ = 1,500 + (4,110 − gold) × 4, so a high in gold becomes a low on the stock and the R is unchanged."""
    one_r = equity * risk_pct / 100

    def m(g: float) -> float:
        return round(1500 + (4110 - g) * 4, 2)
    entry, stop, t1, final = m(4117), m(4127), m(4100), m(4070)
    risk = entry - stop
    shares = min(int(one_r // risk), int(equity * max_position_pct / 100 // entry))
    r1, rf = round((t1 - entry) / risk, 2), round((final - entry) / risk, 2)
    both = round(0.5 * r1 + 0.5 * rf, 2)
    return {
        "original": {"market": "Gold (XAUUSD) sell, 15m, $10,000 account, 1% = $100",
                     "stages": [["1. Bias", "Daily bearish (LH/LL + BOS down), price in Daily premium, previous day's low 4,070 untouched: sells only."],
                                ["2. Levels", "PDL 4,070, daily open 4,110, Asian range 4,104–4,118."],
                                ["3. Time", "London open, no major news ahead."],
                                ["4. Trap", "Sweep above the Asian high 4,118 to 4,124 (above the open, in premium); the 15m closes back inside at 4,115 with a long upper wick."],
                                ["5. Confirmation", "Bearish displacement breaks the minor low 4,108 (CHoCH) to 4,100; FVG 4,112–4,116."],
                                ["6. Entry", "Fib 4,124 → 4,100: OTE 4,115–4,119, 70.5% = 4,117 overlaps the FVG above the open: sell limit 4,117."],
                                ["7. Risk", "Stop 4,127 (10 points), 0.10 lots = $100. T1 4,100 (+17): close half, stop to breakeven. Final 4,070 (+47) ≈ 4.7R."]],
                     "entry": 4117, "stop": 4127, "t1": 4100, "final": 4070, "r_t1": 1.7, "r_final": 4.7},
        "nse": {"market": "NSE stock, Daily chart with 4H for confirmation, cash delivery: the sell mirrored as a long",
                "why_changed": ("Delivery can't short, so the setup is mirrored: the gold high sweep becomes a low sweep on a stock in an uptrend "
                                "(₹ = 1,500 + (4,110 − gold) × 4, so 1R fits inside the position cap). London / New York don't exist on NSE; on a Daily swing chart the time stage "
                                "means no entry just before results or other event days."),
                "stages": [["1. Bias", f"Weekly and Daily bullish (HH/HL + BOS up), the stock has pulled back into Daily discount, last week's high ₹{final:,.2f} is untouched: buys only."],
                           ["2. Levels", f"Last week's high ₹{final:,.0f}, this week's open ₹1,500, Monday–Tuesday range ₹{m(4118):,.0f}–{m(4104):,.0f}."],
                           ["3. Time", "No results, RBI policy or budget in the next sessions (event dates in the execution settings)."],
                           ["4. Trap", f"Wednesday dips under the range low ₹{m(4118):,.0f} to ₹{m(4124):,.2f} (below the open, in discount) and closes back inside at ₹{m(4115):,.2f} with a long lower wick."],
                           ["5. Confirmation", f"On 4H a strong green push breaks the minor high ₹{m(4108):,.2f} (CHoCH) to ₹{t1:,.2f} and leaves an FVG ₹{m(4116):,.2f}–{m(4112):,.2f}."],
                           ["6. Entry", f"Fib ₹{m(4124):,.2f} → ₹{t1:,.2f}: OTE ₹{m(4119):,.2f}–{m(4115):,.2f}, 70.5% ≈ ₹{entry:,.2f} overlaps the FVG below the open: buy limit ₹{entry:,.2f}."],
                           ["7. Risk", f"Stop ₹{stop:,.2f} (₹{risk:,.2f} a share), {shares} shares = 1R ₹{shares * risk:,.0f}. T1 ₹{t1:,.2f} = {r1}R: sell half, stop to breakeven. Final ₹{final:,.2f} = {rf}R."]],
                "entry": entry, "stop": stop, "t1": t1, "final": final, "r_t1": r1, "r_final": rf, "both_r": both, "shares": shares,
                "position": round(shares * entry, 2), "risk_rupees": round(shares * risk, 2)},
        "skip": ["Unclear higher-timeframe bias (stage 1).", "Event day or thin window (stage 3).", "Sweep with no displacement / CHoCH (stage 5).",
                 "Price never comes back to the OTE (stage 6): accept the missed move.", "Reward to the final target under 1:2 (stage 7).",
                 "Daily loss limit or 2 losses in a row already hit (the risk gate)."],
        "one_r": one_r,
    }
