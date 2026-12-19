"""Confluence scoring (video 19): stack independent evidence on one setup at a zone.

Candidates are confirmed tests of a zone: supply/demand zones (video 18), valid order blocks (video 12) and
fair value gaps (video 13). Each is scored on the video's five core factors, one per independent framework:

  1. Structure  - higher-timeframe trend vs the trade direction.
  2. Level      - is the zone itself significant (quality S/D zone, valid OB, strong or high-volume FVG)?
  3. Liquidity  - was a stop pool swept in the trade direction before price reached the zone?
  4. Time       - NSE opening or closing hour, for intraday entries only; not applicable on 4H / Daily.
  5. Reaction   - a confirmation candle that actually closed in the trade direction with a real body.

Independence: the 8-factor checklist from the video is shown too, but its items are grouped into those five
frameworks and each framework counts at most once. The nested order block and discount/premium pricing are
part of the Level framework (same zone and swing data); the LTF CHoCH/BOS and the rejection close are both
the Reaction framework (same candles); a zone born from a BOS displacement is Structure on the chart itself,
which is NOT counted again on top of the higher-timeframe trend. Volume is used only as a reducer (low
volume period), never as an extra factor, because volume confirmation already feeds the FVG "high-volume"
level test.

Reducers: against higher-timeframe structure, a tested/stale zone, a low-volume period, a weak or ambiguous
reaction. Weak or conflicting confluence says "cut size or pass". Analysis only: nothing places an order.
"""
from __future__ import annotations

from datetime import datetime
from typing import Callable

from pydantic import BaseModel, Field

from app.analysis.candles import measure
from app.analysis.fvg import Fvg
from app.analysis.liquidity import LiquidityResult
from app.analysis.orderblocks import OrderBlock
from app.analysis.premium_discount import PdParams, PdRange, half_of, location_at, zone_location
from app.analysis.sessions import SessionResult
from app.analysis.structure import QualityCheck, StructureResult
from app.analysis.supplydemand import SdZone, SupplyDemandParams, ZoneSetup, track
from app.analysis.volume import VolumeResult
from app.core.models import Candle

INTRADAY_MAX_MINUTES = 60  # entries on 1H and below get the session factor; 4H and Daily do not


class ConfluenceParams(BaseModel):
    min_factors: int = Field(3, ge=1, le=5, description="Independent factors needed for meaningful confluence (video: 3).")
    sweep_lookback: int = Field(10, ge=1, le=100, description="Candles before the entry in which a sweep counts as 'before the zone'.")
    bos_window: int = Field(5, ge=0, le=50, description="8-factor item 2: a BOS within this many candles of the zone's departure.")
    weak_body_pct: float = Field(0.4, ge=0, le=1, description="Weak reaction: the confirming candle's body is below this share of its range.")
    stale_visit: int = Field(2, ge=2, le=10, description="A setup on this visit or later counts as a tested / stale zone.")
    min_rr: float = Field(3.0, ge=0.5, le=20, description="Risk:reward at or above this is flagged (video: 1:3 or better).")
    stop_buffer_pct: float = Field(0.05, ge=0, le=2, description="Stop this % beyond the whole zone and the sweep wick.")
    include_obs: int = Field(1, ge=0, le=1, description="1 = score confirmed order block tests too, not only supply/demand zones.")
    include_fvgs: int = Field(1, ge=0, le=1, description="1 = score confirmed fair value gap tests too.")
    include_breakers: int = Field(1, ge=0, le=1, description="1 = score breaker / mitigation block returns too (video 26).")


class Factor(BaseModel):
    key: str  # "structure" | "level" | "liquidity" | "time" | "reaction"
    status: str  # "met" | "not_met" | "n/a"
    detail: str


class ConfluenceSetup(BaseModel):
    zone_kind: str  # "supply" | "demand" | "OB" | "FVG"
    zone_id: int
    direction: str
    top: float
    bottom: float
    touch_index: int
    entry_index: int
    entry_ts: datetime
    confirmation: str
    factors: list[Factor]
    met: int  # independent factors met
    applicable: int
    checklist: list[QualityCheck]  # the video's 8-factor example (mirrored for bearish); n/a = passed None
    reducers: list[str]
    grade: str  # "A" | "B" | "C" | "D"
    verdict: str  # "meaningful confluence" | "cut size or pass"
    entry: float
    stop: float
    target: float | None = None
    target_source: str | None = None
    rr: float | None = None
    meets_rr: bool = False
    outcome: str = "open"
    outcome_index: int | None = None
    result_r: float | None = None
    note: str = ""
    # video 24: where the zone sits in the impulse range live at the entry
    location: str | None = None  # "discount" | "premium" | "straddles"
    range_low: float | None = None
    range_high: float | None = None
    equilibrium: float | None = None
    position_pct: float | None = None  # entry as % of the range (0 = low, 100 = high)
    pd_checklist: list[QualityCheck] = []  # the video's 5 questions
    inducement_level: float | None = None  # video 25: inducement swept before the zone, or the bait the zone sits on
    inducement_swept: bool | None = None  # True = swept before entry, False = the zone is the bait, None = none found
    break_verdict: str | None = None  # video 28: latest key-level break before the entry: sweep / breakout / mixed
    break_level: float | None = None
    amd_note: str | None = None  # video 29: entry vs the week / day open when the AMD bias agrees
    ote_note: str | None = None  # video 30: where the entry sits in the latest qualifying leg's 62-79% zone (note only)


class WorkflowStep(BaseModel):
    step: int
    title: str
    status: str  # "ok" | "wait" | "warn" | "n/a"
    detail: str


class ConfluenceResult(BaseModel):
    setups: list[ConfluenceSetup]
    workflow: list[WorkflowStep]


def _pseudo_zones(candles: list[Candle], obs: list[OrderBlock], fvgs: list[Fvg], p: ConfluenceParams,
                  breakers: list | None = None) -> list[SdZone]:
    """Order blocks and FVGs as zones, so the supply/demand visit and confirmation logic is reused as is."""
    out: list[SdZone] = []
    if p.include_obs:
        for o in obs:
            if o.valid:
                out.append(SdZone(id=o.id, kind="OB", direction=o.direction, top=o.high, bottom=o.low, base_start=o.index,
                                  base_end=o.index, departure_end=o.known_index, known_index=o.known_index, ts=o.ts,
                                  base_candles=1, move_ratio=o.displacement, checks=[], score=o.criteria_met, quality="high"))
    if p.include_fvgs:
        for g in fvgs:
            out.append(SdZone(id=g.id, kind="FVG", direction=g.direction, top=g.top, bottom=g.bottom, base_start=g.index - 1,
                              base_end=g.index, departure_end=g.known_index, known_index=g.known_index, ts=g.start_ts,
                              base_candles=1, move_ratio=g.size_ratio, checks=[], score=g.strength_score,
                              quality="high" if g.strength == "strong" else "low"))
    if p.include_breakers:  # video 26: failed order blocks that flipped sides
        for b in breakers or []:
            out.append(SdZone(id=b.id, kind="BB" if b.kind == "breaker" else "MB", direction=b.direction, top=b.top, bottom=b.bottom,
                              base_start=b.ob_index, base_end=b.ob_index, departure_end=b.break_index, known_index=b.known_index,
                              ts=b.ob_ts, base_candles=1, move_ratio=1.0, checks=[], score=int(b.displacement),
                              quality="high" if b.displacement else "low"))
    return out


def _swing_range(ext: StructureResult, t: int) -> tuple[float, float] | None:
    hs = [s for s in ext.swings if s.kind == "high" and s.confirmed_index <= t]
    ls = [s for s in ext.swings if s.kind == "low" and s.confirmed_index <= t]
    return (ls[-1].price, hs[-1].price) if hs and ls else None


def _target(direction: str, entry: float, t: int, zones: list[SdZone], ext: StructureResult, candles: list[Candle],
            htf: tuple[StructureResult, list[Candle], Callable[[int], int]] | None):
    bull = direction == "bullish"
    best = None

    def take(price: float, src: str):
        nonlocal best
        if ((price > entry) if bull else (price < entry)) and (best is None or ((price < best[0]) if bull else (price > best[0]))):
            best = (price, src)
    for o in zones:
        if o.direction != direction and o.kind in ("supply", "demand") and o.known_index <= t and \
                (o.invalidated_index is None or o.invalidated_index > t):
            take(o.bottom if bull else o.top, f"next {o.kind} zone")
    kind = "high" if bull else "low"
    for s in ext.swings:
        if s.kind == kind and s.confirmed_index <= t and not any(
                (c.high > s.price) if bull else (c.low < s.price) for c in candles[s.index + 1:t + 1]):
            take(s.price, f"swing {kind}")
    if htf:
        h, hc, closed = htf
        k = closed(t)
        for s in h.swings:
            if s.kind == kind and s.confirmed_index <= k and not any(
                    (c.high > s.price) if bull else (c.low < s.price) for c in hc[s.index + 1:k + 1]):
                take(s.price, f"higher-timeframe swing {kind}")
    return best


def score_setup(z: SdZone, s: ZoneSetup, candles: list[Candle], interval_minutes: int, ext: StructureResult,
                internal: StructureResult, liquidity: LiquidityResult, fvgs: list[Fvg], volume: VolumeResult,
                sessions: SessionResult, sd_zones: list[SdZone], htf_trend_at: Callable[[datetime], str | None] | None,
                htf: tuple[StructureResult, list[Candle], Callable[[int], int]] | None, low_volume_ratio: float,
                p: ConfluenceParams, pd_ranges: list[PdRange] | None = None, pdp: PdParams | None = None,
                inducements: list | None = None, breaks: list | None = None, amd_periods: list | None = None,
                ote_setups: list | None = None) -> ConfluenceSetup:
    bull = z.direction == "bullish"
    t, e = s.touch_index, s.entry_index
    c = candles[e]
    m = measure(c)
    # 1. Structure: higher-timeframe trend at the entry candle's time.
    ht = htf_trend_at(c.ts) if htf_trend_at else None
    opp = "bearish" if bull else "bullish"
    f1 = Factor(key="structure", status="met" if ht == z.direction else "not_met",
                detail=f"Higher timeframe {ht or 'unknown'} vs a {'long' if bull else 'short'}.")
    # 2. Level: is the zone itself significant?
    if z.kind in ("supply", "demand"):
        sig, why = z.quality in ("high", "medium"), f"{z.quality}-quality {z.kind} zone ({z.score}/3)"
    elif z.kind == "OB":
        sig, why = True, "valid order block (all criteria met)"
    elif z.kind in ("BB", "MB"):
        name = "breaker block" if z.kind == "BB" else "mitigation block"
        sig, why = z.quality == "high", f"{name} ({'displacement break' if z.quality == 'high' else 'no displacement: weak'})"
    else:
        g = next((x for x in fvgs if x.id == z.id), None)
        hv = bool(g and g.volume and g.volume.verdict == "confirms")
        sig = bool(g and (g.strength == "strong" or hv))
        why = f"FVG {'strong' if g and g.strength == 'strong' else 'weak'}{', high-volume displacement' if hv else ''}"
    f2 = Factor(key="level", status="met" if sig else "not_met", detail=why.capitalize() + ".")
    # 3. Liquidity: a sweep in the trade direction before the entry.
    # Video 28: breaks of key levels judged on the five signs, as known at the entry (verdict final by then).
    recent = [b for b in (breaks or []) if e - p.sweep_lookback <= b.index and b.known_index <= e]
    accepted = {b.pool_id for b in recent if b.verdict == "breakout"}
    sw = [x for x in liquidity.sweeps if x.direction == z.direction and e - p.sweep_lookback <= x.index <= e
          and x.status != "broke_through" and x.pool_id not in accepted]
    # A break judged a sweep on the far side is the same liquidity framework as a sweep, not a new factor.
    swept_brk = [b for b in recent if b.verdict == "sweep" and b.side == ("down" if bull else "up")]
    if not sw and swept_brk:
        sw = [x for x in liquidity.sweeps if x.pool_id == swept_brk[-1].pool_id] or []
    # Video 25: a swept inducement in front of the zone is the same framework (a liquidity grab), not a new factor.
    idm = [i for i in (inducements or []) if i.labelled and i.direction == z.direction and i.swept_index is not None
           and e - 3 * p.sweep_lookback <= i.swept_index <= e and ((i.level > z.top) if bull else (i.level < z.bottom))]
    f3 = Factor(key="liquidity", status="met" if sw or idm or swept_brk else "not_met",
                detail=(f"{'Sell' if bull else 'Buy'}-side liquidity swept at {sw[-1].level:,.2f} before the entry." if sw
                        else f"Inducement at {idm[-1].level:,.2f} swept before price reached the zone." if idm
                        else f"No {'sell' if bull else 'buy'}-side sweep in the {p.sweep_lookback} candles before the entry."))
    # 4. Time: NSE opening / closing hour for intraday entries only.
    seg = sessions.candle_segments[e] if sessions.available and e < len(sessions.candle_segments) else None
    if interval_minutes > INTRADAY_MAX_MINUTES:
        f4 = Factor(key="time", status="n/a", detail="Swing timeframe: session timing not applicable (not penalised).")
    else:
        f4 = Factor(key="time", status="met" if seg in ("opening", "closing") else "not_met",
                    detail=f"Entry in the {seg or 'off-hours'} segment" +
                           (" (active NSE window)." if seg in ("opening", "closing") else " (not the opening or closing hour)."))
    # 5. Reaction: the confirming candle closed in the trade direction with a real body.
    strong_react = m["direction"] == z.direction and m["body_pct"] >= p.weak_body_pct or s.confirmation == "internal CHoCH"
    f5 = Factor(key="reaction", status="met" if strong_react else "not_met",
                detail=f"{s.confirmation.capitalize()}, body {m['body_pct']:.0%} of the range.")
    factors = [f1, f2, f3, f4, f5]
    met = sum(f.status == "met" for f in factors)
    applicable = sum(f.status != "n/a" for f in factors)

    # The video's 8-factor checklist, mirrored for bearish.
    bos = [ev for ev in ext.events if ev.kind == "BOS" and ev.direction == z.direction
           and z.base_end <= ev.index <= z.departure_end + p.bos_window]
    # Discount / premium (video 24): the impulse range that broke structure, as known at the entry candle.
    pdp = pdp or PdParams()
    prng = location_at(candles, pd_ranges, e, pdp.equilibrium_pct) if pd_ranges is not None else None
    loc = None
    if prng:
        loc, _w = zone_location(z.direction, z.top, z.bottom, prng)
        disc = loc == ("discount" if bull else "premium") and prng.direction == z.direction
        disc_detail = (f"Zone {z.bottom:,.2f}–{z.top:,.2f} is in {loc} of the {prng.direction} leg "
                       f"{prng.low:,.2f}–{prng.high:,.2f} (50% = {prng.equilibrium:,.2f}).")
    elif pd_ranges is not None:
        disc, disc_detail = None, "No live impulse range at the entry (none yet, or the last leg was broken)."
    else:
        rng = _swing_range(ext, e)
        if rng:
            mid = (rng[0] + rng[1]) / 2
            disc = (z.top <= mid) if bull else (z.bottom >= mid)
            disc_detail = f"Zone {'top' if bull else 'bottom'} {z.top if bull else z.bottom:,.2f} vs 50% of the swing range {mid:,.2f}."
        else:
            disc, disc_detail = None, "No complete swing range yet."
    nested = z.kind == "OB" or z.ob_id is not None or (z.kind == "FVG" and any(g.id == z.id and g.ob_id is not None for g in fvgs))
    ltf = [ev for ev in internal.events if ev.direction == z.direction and t <= ev.index <= e]
    closes_out = (c.close > z.top) if bull else (c.close < z.bottom)
    word = "Daily" if htf is None else "Higher-timeframe"
    checklist = [
        QualityCheck(name="htf_structure", passed=ht == z.direction, detail=f"{word} structure {ht or 'unknown'}."),
        QualityCheck(name="zone_from_bos", passed=bool(bos), detail="Zone formed by a BOS displacement." if bos else "No BOS from this zone's move."),
        QualityCheck(name="nested_ob", passed=nested, detail="Order block nested in the zone." if nested else "No nested order block."),
        QualityCheck(name="discount" if bull else "premium", passed=disc, detail=disc_detail),
        QualityCheck(name="sweep", passed=bool(sw), detail=f3.detail),
        QualityCheck(name="session", passed=None if f4.status == "n/a" else f4.status == "met", detail=f4.detail),
        QualityCheck(name="ltf_choch_bos", passed=bool(ltf), detail=(f"Internal {ltf[-1].kind} {ltf[-1].direction} inside the zone."
                                                                     if ltf else "No internal CHoCH/BOS inside the zone.")),
        QualityCheck(name="rejection_close", passed=closes_out,
                     detail=f"Confirmation closed {'above' if bull else 'below'} the zone." if closes_out else "Confirmation closed inside the zone."),
    ]

    reducers = []
    if ht == opp:
        reducers.append("Against higher-timeframe structure.")
    if s.visit >= p.stale_visit or z.status == "weakened":
        reducers.append(f"Tested / stale zone (visit {s.visit}).")
    vr = volume.candles[e].ratio if e < len(volume.candles) else 1.0
    if (interval_minutes <= INTRADAY_MAX_MINUTES and seg == "lull") or vr <= low_volume_ratio:
        reducers.append(f"Low-volume period ({'midday lull, ' if seg == 'lull' and interval_minutes <= INTRADAY_MAX_MINUTES else ''}volume {vr:.1f}x average).")
    if not strong_react:
        reducers.append("Weak or ambiguous reaction.")
    # Video 25: the zone itself looks like inducement (bait) when it holds a labelled inducement level with a
    # better untouched zone beyond it.
    bait = [i for i in (inducements or []) if i.labelled and i.direction == z.direction and i.confirmed_index <= e
            and z.bottom <= i.level <= z.top]
    if bait:
        reducers.append(f"Looks like inducement: a better untouched zone sits {'below' if bull else 'above'} ({bait[-1].level:,.2f}).")
    mixed = [b for b in recent if b.verdict == "mixed"]
    if mixed:
        reducers.append(f"Unclear break at {mixed[-1].level:,.2f} (mixed signs): a coin flip with a spread.")
    against = [b for b in recent if b.verdict == "breakout" and b.side == ("down" if bull else "up")]
    if against:
        reducers.append(f"Price was accepted {'below' if bull else 'above'} {against[-1].level:,.2f} (real break): don't fade it.")
    if z.kind == "MB":
        reducers.append("Mitigation block (no sweep before the break): lower confidence, half size.")
    # Video 29: AMD on the parent candle (week / day). The sweep and FVG already count elsewhere, so only reducers:
    # buying inside the accumulation range, or on the wrong side of the period open while its bias agrees.
    per = next((a for a in (amd_periods or []) if a.start_index <= e <= a.end_index), None)
    amd_note = None
    if per is not None and per.bias == z.direction:
        if e > per.accum_end and per.accum_low <= c.close <= per.accum_high and per.manipulation_index is None:
            reducers.append(f"Inside the accumulation range {per.accum_low:,.2f}–{per.accum_high:,.2f} before any manipulation: no edge.")
        wrong_side = c.close > per.open if bull else c.close < per.open
        amd_note = (f"{'Above' if bull else 'Below'} the period open {per.open:,.2f}: lower probability (video 29)." if wrong_side
                    else f"{'Below' if bull else 'Above'} the period open {per.open:,.2f}, in the manipulation zone (video 29).")
    wrong = "premium" if bull else "discount"
    if prng and pdp.wrong_half_reducer and loc == wrong:
        reducers.append(f"Zone in {wrong} of the range ({'buying expensive' if bull else 'selling cheap'}).")
    grade = ("A" if met >= 4 and not reducers else "B" if met >= p.min_factors and len(reducers) <= 1
             else "C" if met >= 2 and len(reducers) <= 1 else "D")
    in_wrong_half = bool(prng and pdp.wrong_half_reducer and loc == wrong)  # video 24: wrong half = wait
    verdict = ("meaningful confluence" if met >= p.min_factors and len(reducers) <= 1 and ht != opp and not in_wrong_half
               else "cut size or pass")

    # Entry / stop beyond the whole zone and sweep wick / target.
    entry = c.close
    lows = [x.low for x in candles[t:e + 1]] + [z.bottom] + ([x.extreme for x in sw] if bull else [])
    highs = [x.high for x in candles[t:e + 1]] + [z.top] + ([x.extreme for x in sw] if not bull else [])
    edge = min(lows) if bull else max(highs)
    stop = edge * (1 - p.stop_buffer_pct / 100) if bull else edge * (1 + p.stop_buffer_pct / 100)
    risk = abs(entry - stop)
    tg = _target(z.direction, entry, e, sd_zones, ext, candles, htf)
    rr = abs(tg[0] - entry) / risk if tg and risk > 0 else None
    out = ConfluenceSetup(zone_kind=z.kind, zone_id=z.id, direction=z.direction, top=z.top, bottom=z.bottom, touch_index=t,
                          entry_index=e, entry_ts=c.ts, confirmation=s.confirmation, factors=factors, met=met,
                          applicable=applicable, checklist=checklist, reducers=reducers, grade=grade, verdict=verdict,
                          entry=entry, stop=round(stop, 2), target=tg[0] if tg else None, target_source=tg[1] if tg else None,
                          rr=round(rr, 2) if rr is not None else None, meets_rr=rr is not None and rr >= p.min_rr)
    if tg and risk > 0:
        for k in range(e + 1, len(candles)):
            x = candles[k]
            hs = x.low <= stop if bull else x.high >= stop
            hit = x.high >= tg[0] if bull else x.low <= tg[0]
            if hs or hit:  # both in one candle = stopped (conservative)
                out.outcome, out.outcome_index, out.result_r = ("stopped", k, -1.0) if hs else ("target", k, out.rr)
                break
    if prng:
        out.location, out.range_low, out.range_high, out.equilibrium = loc, prng.low, prng.high, prng.equilibrium
        out.position_pct = half_of(entry, prng.low, prng.high, pdp.equilibrium_pct)[0]
    good = "discount" if bull else "premium"
    out.inducement_level = idm[-1].level if idm else (bait[-1].level if bait else None)
    out.inducement_swept = True if idm else (False if bait else None)
    if recent:
        out.break_verdict, out.break_level = recent[-1].verdict, recent[-1].level
    out.amd_note = amd_note
    # Video 30: OTE is a refinement of the same level and sweep already counted, so it is a note, never a factor.
    leg = next((o for o in reversed(ote_setups or []) if o.direction == z.direction and o.known_index <= e
                and e <= o.known_index + 30 and o.state not in ("against_bias", "forming")), None)
    if leg is not None:
        span = leg.extreme - leg.origin
        pct = (leg.extreme - c.close) / span * 100 if span else 0
        out.ote_note = (f"Entry at {pct:.0f}% of the leg {leg.origin:,.2f} → {leg.extreme:,.2f}: "
                        + ("inside the 62–79% OTE zone (video 30)." if leg.zone[0] <= c.close <= leg.zone[1]
                           else "outside the OTE zone (video 30)."))
    out.pd_checklist = [
        QualityCheck(name="trend", passed=ht == z.direction if ht in ("bullish", "bearish") else None,
                     detail=f"Higher timeframe {ht or 'unknown'}; chart trend {ext.trend_by_bar[e]}."),
        QualityCheck(name="range_from_latest_impulse", passed=prng is not None,
                     detail=f"{prng.source} leg {prng.low:,.2f}–{prng.high:,.2f}." if prng else "No live impulse range."),
        QualityCheck(name="correct_half", passed=(loc == good) if prng else None, detail=disc_detail),
        QualityCheck(name="zone_in_half", passed=(loc == good and sig) if prng else None,
                     detail=f"{'Significant' if sig else 'Weak'} {z.kind} zone" + (f" in {loc}." if loc else ".")),
        QualityCheck(name="sweep_and_reaction", passed=bool(sw) and strong_react,
                     detail=f"{'Sweep' if sw else 'No sweep'}; {'clear' if strong_react else 'weak'} reaction."),
    ]
    passed8 = sum(1 for q in checklist if q.passed)
    n8 = sum(1 for q in checklist if q.passed is not None)
    out.note = (f"{'Long' if bull else 'Short'} at the {z.kind} {z.bottom:,.2f}–{z.top:,.2f}: {met}/{applicable} independent "
                f"factors, {passed8}/{n8} checklist items, grade {grade}: {verdict}.")
    return out


def workflow(candles: list[Candle], interval_minutes: int, ext: StructureResult, htf_trend: str | None,
             liquidity: LiquidityResult, sessions: SessionResult, sd_zones: list[SdZone], obs: list[OrderBlock],
             setups: list[ConfluenceSetup]) -> list[WorkflowStep]:
    n = len(candles)
    last = candles[-1]
    steps = [WorkflowStep(step=1, title="Higher-timeframe bias", status="ok" if htf_trend in ("bullish", "bearish") else "wait",
                          detail=f"Higher timeframe is {htf_trend or 'not available'}." +
                                 (" Wait for a clear direction." if htf_trend not in ("bullish", "bearish") else ""))]
    live_z = [z for z in sd_zones if z.status != "invalidated"]
    live_ob = [o for o in obs if o.valid and o.status != "invalidated"]
    steps.append(WorkflowStep(step=2, title="Significant levels marked", status="ok" if live_z or live_ob else "wait",
                              detail=f"{len(live_z)} live supply/demand zone(s), {len(live_ob)} live order block(s), "
                                     f"{len([s for s in ext.swings if s.level != 'minor'])} intermediate+ swings."))
    ev = ext.events[-1] if ext.events else None
    steps.append(WorkflowStep(step=3, title="Structure narrative", status="ok" if ev else "wait",
                              detail=(f"Last {ev.kind} {ev.direction} at {ev.level:,.2f} ({n - 1 - ev.index} candles ago), trend {ext.trend}."
                                      if ev else "No BOS or CHoCH yet.")))
    sw = liquidity.sweeps[-1] if liquidity.sweeps else None
    pools = [pl for pl in liquidity.pools if pl.status == "active"]
    near_z = min(live_z, key=lambda z: min(abs(z.top - last.close), abs(z.bottom - last.close)), default=None)
    waiting = None
    if near_z:
        bull = near_z.direction == "bullish"
        cands = [pl for pl in pools if pl.side == ("sell_side" if bull else "buy_side")
                 and (near_z.top < pl.level < last.close if bull else last.close < pl.level < near_z.bottom)]
        waiting = max(cands, key=lambda x: x.level) if bull and cands else (min(cands, key=lambda x: x.level) if cands else None)
    recent = sw is not None and n - 1 - sw.index <= 10
    steps.append(WorkflowStep(step=4, title="Liquidity status", status="warn" if waiting else "ok" if recent else "wait",
                              detail=(f"A stop pool at {waiting.level:,.2f} sits between price and the nearest zone; it may be taken first."
                                      if waiting else f"Recent sweep at {sw.level:,.2f} ({sw.status})." if recent
                                      else "No recent sweep.")))
    if interval_minutes > INTRADAY_MAX_MINUTES:
        steps.append(WorkflowStep(step=5, title="Session timing", status="n/a", detail="Swing timeframe: not applicable."))
    else:
        cur = sessions.current
        steps.append(WorkflowStep(step=5, title="Session timing", status="ok" if cur and cur.key in ("opening", "closing") else "warn",
                                  detail=f"Now in the {cur.label.lower() if cur else 'off-hours'} segment."))
    inside = [z for z in live_z if last.low <= z.top and last.high >= z.bottom]
    latest = setups[-1] if setups else None
    if latest and latest.entry_index >= n - 3:
        st = WorkflowStep(step=6, title="Entry reaction", status="ok" if latest.verdict == "meaningful confluence" else "warn",
                          detail=f"Confirmed {latest.direction} setup: grade {latest.grade}, {latest.verdict}.")
    elif inside:
        st = WorkflowStep(step=6, title="Entry reaction", status="wait",
                          detail=f"Price is inside the {inside[0].kind} zone {inside[0].bottom:,.2f}–{inside[0].top:,.2f}: wait for the reaction.")
    else:
        st = WorkflowStep(step=6, title="Entry reaction", status="wait", detail="Price is not at a zone: nothing to act on.")
    steps.append(st)
    return steps


def analyze_confluence(candles: list[Candle], interval_minutes: int, ext: StructureResult, internal: StructureResult,
                       liquidity: LiquidityResult, obs: list[OrderBlock], fvgs: list[Fvg], volume: VolumeResult,
                       sessions: SessionResult, sd_zones: list[SdZone], htf_trend: str | None,
                       htf_trend_at: Callable[[datetime], str | None] | None,
                       htf: tuple[StructureResult, list[Candle], Callable[[int], int]] | None, low_volume_ratio: float,
                       sdp: SupplyDemandParams, p: ConfluenceParams | None = None,
                       pd_ranges: list[PdRange] | None = None, pdp: PdParams | None = None,
                       inducements: list | None = None, breaks: list | None = None, breakers: list | None = None,
                       amd_periods: list | None = None, ote_setups: list | None = None) -> ConfluenceResult:
    p = p or ConfluenceParams()
    pseudo = _pseudo_zones(candles, obs, fvgs, p, breakers)
    track(candles, pseudo, ext.swings, internal.events, [], sdp)
    out = []
    for z in sd_zones + pseudo:
        for s in z.setups:
            out.append(score_setup(z, s, candles, interval_minutes, ext, internal, liquidity, fvgs, volume, sessions,
                                   sd_zones, htf_trend_at, htf, low_volume_ratio, p, pd_ranges, pdp, inducements, breaks, amd_periods, ote_setups))
    out.sort(key=lambda x: (x.entry_index, x.zone_kind))
    return ConfluenceResult(setups=out, workflow=workflow(candles, interval_minutes, ext, htf_trend, liquidity, sessions,
                                                          sd_zones, obs, out))

