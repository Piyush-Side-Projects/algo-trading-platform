"""Inducement (video 25): the obvious early level in front of the real zone.

In an uptrend (mirrored for a downtrend) the first small higher low after a BOS, a neat double bottom or
trendline, sitting in premium above a clean unmitigated order block / demand zone in discount, is bait: early
buyers' stops sit just under it, and that sell-side pool is what larger players sweep to fill at the real zone.

Rules, built on the existing pieces (no new swing rules):
- Real POI first. For the live premium/discount range (video 24) the POI is the nearest valid order block or
  supply/demand zone in the trade direction that sits in the correct half (discount for longs) and is still
  untouched. No POI → nothing is labelled inducement (mistake 1: not every minor swing is inducement).
- Candidates are internal (minor) swing lows formed after the range's break and above the POI. Five signs:
    1. first_pullback    the first internal higher low after the BOS
    2. too_obvious       a clean textbook swing (holds >= `obvious_strength` candles each side) or the third
                         touch of a rising trendline through two earlier internal lows
    3. in_premium        the low sits above the range's 50% line
    4. better_zone_below the real POI sits untouched below it (always true once a POI exists)
    5. equal_lows        another low within `equal_pct` (double bottom / clustered lows). A double bottom counts
                         here only, not again under "too obvious".
  `min_signs` (2) or more = likely trap → labelled inducement.
- Golden rule, "no inducement, no entry": wait for a candle to trade below the inducement (the sweep), then for
  price to reach the POI, then for a reaction there: a candle that closes back above the POI in the trade
  direction. Sweeping the trap alone is never the trigger.
- Stop beyond the whole POI and the lowest wick since price reached it (+ buffer), never at the inducement.
  Target just below the nearest untaken buy-side pool (`target_buffer_pct` under it), else the range high.
Analysis only: nothing places an order.
"""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from app.analysis.liquidity import LiquidityResult
from app.analysis.premium_discount import PdRange, range_as_of
from app.analysis.structure import StructureResult, avg_range
from app.core.models import Candle


class InducementParams(BaseModel):
    min_signs: int = Field(2, ge=1, le=5, description="Signs needed to call a level inducement (video: 2 or more = likely trap).")
    equal_pct: float = Field(0.1, ge=0, le=2, description="Equal / clustered lows: within this % of each other.")
    obvious_strength: int = Field(3, ge=2, le=10, description="A textbook swing that holds this many candles each side counts as 'too obvious'.")
    trendline_tolerance: float = Field(0.15, ge=0, le=2, description="Third trendline touch within this many average ranges of the line through two earlier lows.")
    stop_buffer_pct: float = Field(0.05, ge=0, le=2, description="Stop this % beyond the POI and the sweep wick.")
    target_buffer_pct: float = Field(0.3, ge=0, le=5, description="Target this % short of the buy-side pool (video: 65,800 under 66,000 ≈ 0.3%).")
    min_rr: float = Field(3.0, ge=0.5, le=20, description="Risk:reward at or above this is flagged.")


class Sign(BaseModel):
    key: str
    met: bool
    detail: str


class Inducement(BaseModel):
    id: str
    range_id: str
    direction: str  # trade direction of the range: "bullish" → the inducement is a low
    index: int  # the swing candle
    ts: datetime
    confirmed_index: int
    level: float  # swing low (high) price: early stops sit just beyond it
    signs: list[Sign]
    score: int
    labelled: bool  # score >= min_signs and a real POI sits behind it
    swept_index: int | None = None


class InducementSetup(BaseModel):
    range_id: str
    direction: str
    poi_kind: str | None = None  # "OB" | "demand" | "supply"
    poi_id: int | None = None
    poi_top: float | None = None
    poi_bottom: float | None = None
    inducement_id: str | None = None
    inducement_level: float | None = None
    state: str  # no_poi | no_inducement | waiting_sweep | swept_waiting_poi | at_poi | entry | invalidated | missed
    swept_index: int | None = None
    poi_index: int | None = None  # first candle at the POI after the sweep
    entry_index: int | None = None
    entry_ts: datetime | None = None
    entry: float | None = None
    stop: float | None = None
    target: float | None = None
    target_source: str | None = None
    rr: float | None = None
    meets_rr: bool = False
    outcome: str | None = None  # "target" | "stopped" | "open"
    outcome_index: int | None = None
    result_r: float | None = None
    note: str = ""


class IndCheck(BaseModel):
    question: str
    passed: bool | None
    detail: str


class InducementResult(BaseModel):
    inducements: list[Inducement]
    setups: list[InducementSetup]  # one per range that had a POI
    current: InducementSetup | None = None
    checklist: list[IndCheck] = []
    warnings: list[str] = []
    unlabelled_obvious: int = 0  # obvious-looking levels with no real POI behind them


def _pois(rng: PdRange, t: int, obs: list, zones: list):
    """Candidate real POIs for the range as of candle t: right direction, correct half, untouched, known by t."""
    bull = rng.direction == "bullish"
    out = []
    for o in obs:
        if o.valid and o.direction == rng.direction and o.known_index <= t and (o.touch_index is None or o.touch_index > t):
            out.append(("OB", o.id, o.high, o.low))
    for z in zones:
        if z.direction == rng.direction and z.known_index <= t and z.kind in ("demand", "supply"):
            touched = any(s.touch_index <= t for s in getattr(z, "setups", [])) or (z.invalidated_index is not None and z.invalidated_index <= t)
            if not touched:
                out.append((z.kind, z.id, z.top, z.bottom))
    eq = rng.equilibrium
    good = [p for p in out if (p[2] <= eq if bull else p[3] >= eq)]
    # The nearest one price would reach first: highest top in discount (lowest bottom in premium).
    return sorted(good, key=lambda p: -p[2] if bull else p[3])


def _signs(c: Candle | None, sw, prev_lows: list, first: bool, rng: PdRange, poi, candles: list[Candle], t: int,
           p: InducementParams) -> list[Sign]:
    bull = rng.direction == "bullish"
    lvl = sw.price
    ar = avg_range(candles, t, 14) or 1.0
    # 2. too obvious: textbook swing, or third touch of a trendline through two earlier lows
    tl = False
    if len(prev_lows) >= 2:
        a, b = prev_lows[-2], prev_lows[-1]
        rising = (a.price < b.price < lvl) if bull else (a.price > b.price > lvl)
        if rising and b.index != a.index:
            proj = a.price + (b.price - a.price) * (sw.index - a.index) / (b.index - a.index)
            tl = abs(proj - lvl) <= p.trendline_tolerance * ar
    obvious = sw.strength >= p.obvious_strength or tl
    eq_lows = [x for x in prev_lows if abs(x.price - lvl) <= lvl * p.equal_pct / 100]
    prem = (lvl > rng.equilibrium) if bull else (lvl < rng.equilibrium)
    half = "premium" if bull else "discount"
    return [
        Sign(key="first_pullback", met=first, detail="First internal pullback after the break." if first else "Not the first pullback."),
        Sign(key="too_obvious", met=obvious, detail=("Third touch of a clean trendline." if tl else
                                                    f"Textbook swing holding {sw.strength} candles each side." if obvious else "Not especially clean.")),
        Sign(key="in_" + half, met=prem, detail=f"{lvl:,.2f} vs 50% {rng.equilibrium:,.2f}: {'in ' + half if prem else 'not in ' + half}."),
        Sign(key="better_zone_beyond", met=poi is not None,
             detail=(f"Untouched {poi[0]} {poi[3]:,.2f}–{poi[2]:,.2f} {'below' if bull else 'above'} it." if poi else "No real zone behind it.")),
        Sign(key="equal_levels", met=bool(eq_lows), detail=(f"Equal to the {'low' if bull else 'high'} at {eq_lows[-1].price:,.2f}." if eq_lows
                                                           else f"No equal {'lows' if bull else 'highs'} nearby.")),
    ]


def _target(direction: str, entry: float, e: int, liquidity: LiquidityResult, rng: PdRange, p: InducementParams):
    bull = direction == "bullish"
    side = "buy_side" if bull else "sell_side"
    best = None
    for pl in liquidity.pools:
        if pl.side != side or pl.status == "merged" or pl.start_index > e or (pl.end_index is not None and pl.end_index <= e):
            continue
        if (pl.level > entry) if bull else (pl.level < entry):
            if best is None or ((pl.level < best.level) if bull else (pl.level > best.level)):
                best = pl
    lvl, src = (best.level, "buy-side liquidity" if bull else "sell-side liquidity") if best else (rng.high if bull else rng.low, "range extreme")
    tgt = lvl * (1 - p.target_buffer_pct / 100) if bull else lvl * (1 + p.target_buffer_pct / 100)
    if (tgt <= entry) if bull else (tgt >= entry):
        return None
    return round(tgt, 2), f"just {'below' if bull else 'above'} {src} at {lvl:,.2f}"


def _run(rng: PdRange, candles: list[Candle], internal: StructureResult, obs: list, zones: list,
         liquidity: LiquidityResult, p: InducementParams, eq_pct: float) -> tuple[list[Inducement], InducementSetup | None, int]:
    n = len(candles)
    bull = rng.direction == "bullish"
    last = min(n - 1, (rng.replaced_index or n) - 1)
    kind = "low" if bull else "high"
    lows = [s for s in internal.swings if s.kind == kind]
    found: list[Inducement] = []
    obvious_no_poi = 0
    seen_first = False
    for sw in lows:
        if sw.index <= rng.break_index or sw.confirmed_index > last:
            continue
        t = sw.confirmed_index
        r_t = range_as_of(candles, rng, t, eq_pct)
        pois = _pois(r_t, t, obs, zones)
        poi = next((q for q in pois if (q[2] < sw.price if bull else q[3] > sw.price)), None)
        prev = [x for x in lows if x.index < sw.index and x.index >= rng.start_index]
        signs = _signs(None, sw, prev, not seen_first, r_t, poi, candles, t, p)
        seen_first = True
        score = sum(s.met for s in signs)
        labelled = poi is not None and score >= p.min_signs
        if not labelled and poi is None and sum(s.met for s in signs if s.key != "better_zone_beyond") >= p.min_signs:
            obvious_no_poi += 1
        found.append(Inducement(id=f"idm-{rng.id}-{sw.index}", range_id=rng.id, direction=rng.direction, index=sw.index,
                                ts=sw.ts, confirmed_index=t, level=sw.price, signs=signs, score=score, labelled=labelled))
    for ind in found:
        for k in range(ind.confirmed_index + 1, last + 1):
            if (candles[k].low < ind.level) if bull else (candles[k].high > ind.level):
                ind.swept_index = k
                break

    # Golden-rule state machine on the first labelled inducement (the guard in front of the door).
    labelled = [i for i in found if i.labelled]
    t0 = labelled[0].confirmed_index if labelled else last
    r0 = range_as_of(candles, rng, t0, eq_pct)
    pois = _pois(r0, t0, obs, zones)
    st = InducementSetup(range_id=rng.id, direction=rng.direction, state="no_poi")
    if not pois:
        st.note = "No untouched order block or zone in the correct half: mark the real zone first."
        return found, st, obvious_no_poi
    ind = labelled[0] if labelled else None
    poi = next((q for q in pois if ind is None or (q[2] < ind.level if bull else q[3] > ind.level)), pois[0])
    st.poi_kind, st.poi_id, st.poi_top, st.poi_bottom = poi[0], poi[1], poi[2], poi[3]
    top, bot = poi[2], poi[3]
    if ind is None:
        st.state = "no_inducement"
        st.note = "No inducement in front of the zone yet: no inducement, no entry."
        return found, st, obvious_no_poi
    st.inducement_id, st.inducement_level = ind.id, ind.level
    if ind.swept_index is None:
        ran = any((c.high > rng.high) if bull else (c.low < rng.low) for c in candles[ind.confirmed_index + 1:last + 1]) \
            or rng.replaced_index is not None
        st.state = "missed" if ran else "waiting_sweep"
        st.note = ("Price ran from the first pullback without sweeping it: a missed trade costs nothing. Don't chase."
                   if ran else f"Wait for a sweep of the inducement at {ind.level:,.2f} before looking at the zone.")
        return found, st, obvious_no_poi
    st.swept_index = ind.swept_index
    st.state = "swept_waiting_poi"
    st.note = "The trap is swept, but that is not the entry: wait for price to reach the zone and react."
    reach = None
    for k in range(ind.swept_index, last + 1):
        c = candles[k]
        if (c.close < bot) if bull else (c.close > top):
            st.state, st.note = "invalidated", f"Closed through the zone at candle {k}: zone failed, no trade."
            return found, st, obvious_no_poi
        if reach is None and ((c.low <= top) if bull else (c.high >= bot)):
            reach = k
            st.poi_index, st.state = k, "at_poi"
            st.note = "Price is in the zone: wait for a reaction candle (sweep and close back out)."
        if reach is not None:
            rb = c.close > c.open if bull else c.close < c.open
            out_ = (c.close > top) if bull else (c.close < bot)
            if rb and out_:
                st.state, st.entry_index, st.entry_ts, st.entry = "entry", k, c.ts, c.close
                ext = min(x.low for x in candles[reach:k + 1]) if bull else max(x.high for x in candles[reach:k + 1])
                edge = min(ext, bot) if bull else max(ext, top)
                stop = edge * (1 - p.stop_buffer_pct / 100) if bull else edge * (1 + p.stop_buffer_pct / 100)
                st.stop = round(stop, 2)
                tg = _target(rng.direction, c.close, k, liquidity, rng, p)
                risk = abs(c.close - stop)
                if tg and risk > 0:
                    st.target, st.target_source = tg
                    st.rr = round(abs(tg[0] - c.close) / risk, 2)
                    st.meets_rr = st.rr >= p.min_rr
                    st.outcome = "open"
                    for j in range(k + 1, n):
                        x = candles[j]
                        hs = x.low <= stop if bull else x.high >= stop
                        hit = x.high >= tg[0] if bull else x.low <= tg[0]
                        if hs or hit:
                            st.outcome, st.outcome_index, st.result_r = ("stopped", j, -1.0) if hs else ("target", j, st.rr)
                            break
                st.note = (f"Inducement swept, zone reached, reaction closed {'above' if bull else 'below'} it: entry {c.close:,.2f}, "
                           f"stop {st.stop:,.2f} beyond the zone and sweep wick (not at the inducement {ind.level:,.2f}).")
                return found, st, obvious_no_poi
    return found, st, obvious_no_poi


def analyze_inducement(candles: list[Candle], interval_minutes: int, internal: StructureResult, ranges: list[PdRange],
                       current: PdRange | None, obs: list, zones: list, liquidity: LiquidityResult,
                       p: InducementParams | None = None, eq_pct: float = 50, ltf_max_minutes: int = 60) -> InducementResult:
    p = p or InducementParams()
    allind: list[Inducement] = []
    setups: list[InducementSetup] = []
    cur = None
    obvious = 0
    for rng in ranges:
        found, st, ob = _run(rng, candles, internal, obs, zones, liquidity, p, eq_pct)
        allind += found
        if st and st.state != "no_poi":
            setups.append(st)
        if current is not None and rng.id == current.id:
            cur, obvious = st, ob
    bull = current is None or current.direction == "bullish"
    half = "discount" if bull else "premium"
    lab = [i for i in allind if current and i.range_id == current.id and i.labelled]
    checklist = [
        IndCheck(question=f"Where is my real POI (order block / zone in {half})?", passed=bool(cur and cur.poi_top is not None) if current else None,
                 detail=(f"{cur.poi_kind} {cur.poi_bottom:,.2f}–{cur.poi_top:,.2f}." if cur and cur.poi_top is not None
                         else "None: no untouched zone in the correct half of the live range." if current else "No live range.")),
        IndCheck(question="Is there an obvious level in front of it acting as inducement?", passed=bool(lab) if cur and cur.poi_top is not None else None,
                 detail=(f"{'Low' if bull else 'High'} {lab[0].level:,.2f}, {lab[0].score}/5 signs: "
                         + ", ".join(s.key.replace('_', ' ') for s in lab[0].signs if s.met) + "." if lab else "None yet.")),
        IndCheck(question="Has that inducement been swept yet?", passed=(cur.swept_index is not None) if cur and lab else None,
                 detail=("Yes." if cur and cur.swept_index is not None else "Not yet.") if lab else "—"),
        IndCheck(question="Has price reached my real zone?", passed=(cur.poi_index is not None) if cur and cur.swept_index is not None else None,
                 detail="Yes." if cur and cur.poi_index is not None else "Not yet."),
        IndCheck(question="Has price shown a clear reaction (sweep and close back out)?", passed=(cur.state == "entry") if cur and cur.poi_index is not None else None,
                 detail=cur.note if cur else ""),
    ]
    warnings: list[str] = []
    if obvious:
        warnings.append(f"{obvious} obvious-looking level(s) have no real zone behind them: not inducement. Mark the real POI first.")
    if cur and cur.state == "swept_waiting_poi":
        warnings.append("The inducement is swept. That is not the entry: price still has to reach your zone and react.")
    if interval_minutes <= ltf_max_minutes:
        warnings.append("Low-timeframe noise: map the real POI and the main inducement on Daily / 4H; use this chart only to refine.")
    if cur and cur.state == "missed":
        warnings.append("This one ran without the sweep. Don't chase it: wait for the next range.")
    if cur and cur.inducement_level is not None:
        warnings.append(f"Stops go beyond the real zone and the sweep wick, never at the inducement ({cur.inducement_level:,.2f}), where retail stops cluster.")
    return InducementResult(inducements=allind, setups=setups, current=cur, checklist=checklist, warnings=warnings,
                            unlabelled_obvious=obvious)


def inducement_example(equity: float = 1_000_000, risk_pct: float = 1.0) -> dict:
    """Video 25's example on an NSE stock (Daily, range ₹1,200 → ₹1,600, order block ₹1,300–1,350 in discount).
    Early buyer at ₹1,480 on the neat higher low (the inducement, ₹1,460), stop ₹1,450 → swept → -1R. Patient
    trader waits for the sweep, the order block and a close back above: ₹1,340, stop ₹1,280, target ₹1,580 → +4R.
    Video: Bitcoin 4H, early 64,800 / stop 64,600, patient 63,400 / 62,800 / 65,800."""
    one_r = equity * risk_pct / 100
    rows = []
    for name, zone, entry, stop, target, res in (
            ("Early buyer (took the bait)", "neat higher low in premium (the inducement)", 1480.0, 1450.0, 1580.0, -1.0),
            ("Patient trader (waited for the sweep)", "discount order block after the sweep + reaction", 1340.0, 1280.0, 1580.0, 4.0)):
        shares = int(one_r // (entry - stop))
        rows.append({"trader": name, "zone": zone, "entry": entry, "stop": stop, "target": target, "shares": shares,
                     "result_r": res, "result_rupees": round(res * shares * (entry - stop), 0),
                     "position": shares * entry})
    return {"low": 1200.0, "high": 1600.0, "equilibrium": 1400.0, "order_block": [1300.0, 1350.0], "inducement": 1460.0,
            "rows": rows, "market": "NSE stock, Daily candles, cash delivery (long only)",
            "original": {"market": "Bitcoin, 4H, points",
                         "summary": ["Early buyer 64,800 on the neat higher low, stop 64,600: swept, -1R.",
                                     "Patient trader 63,400 at the discount order block, stop 62,800, target 65,800: +4R."]},
            "steps": ["After the rally to ₹1,600 the stock pulls back to ₹1,480 and forms a neat higher low at ₹1,460. It looks like a buy, but it is still in premium (above ₹1,400).",
                      "The early buyer buys ₹1,480 with a stop at ₹1,450, just under that low, like everyone else.",
                      "Price rolls over, takes out ₹1,460 and the stops under it (the inducement sweep): the early buyer is out, -1R.",
                      "Price drops into the real zone, the order block at ₹1,300–1,350 in discount, and closes back above it.",
                      "The patient trader buys there: ₹1,340, stop ₹1,280, target ₹1,580. Price rallies: +4R."],
            "note": "Both risk the same 1R (₹10,000). The only difference is waiting for the obvious low to be swept and buying the real zone behind it."}
