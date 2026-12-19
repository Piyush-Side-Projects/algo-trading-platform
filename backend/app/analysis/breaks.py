"""Liquidity sweep vs real breakout (video 28).

Every time price takes a key level (a liquidity pool from video 11: a swing high / low or equal highs / lows), the
break is judged on five signs. Each sign leans "rejection" (a sweep: the orders above / below the level were
grabbed and price fails back inside) or "acceptance" (a real breakout: price is accepted beyond the level and the
old level flips), or stays neutral / pending.

1. Close: a wick beyond with a close back inside = rejection; a strong body close clearly beyond = acceptance.
2. Follow-through (next `follow_candles`): a close back inside = rejection; every close beyond, or a retest of the
   level that holds = acceptance. Pending until the candles exist.
3. Displacement and volume: a strong candle against the break (opposing FVG) or high volume with little progress
   (absorption) = rejection; a strong candle with the break leaving an FVG, with volume = acceptance.
4. Context: against the higher-timeframe trend, deep in premium (for a break up) or obvious bait (equal highs) =
   rejection; with the HTF trend and launched from discount = acceptance.
5. Timing: a gap through the level at the open, the first minutes of the NSE session (intraday), or a news-style
   spike (huge range and volume) = rejection; steady progress into the level = acceptance.

Verdict by majority: at least `majority` signs one way and at most `max_opposing` the other. Otherwise "mixed":
pass. Until follow-through is complete the verdict is "developing" (it can change as candles close). The breakout
candle itself is never traded.

Setups:
* sweep → trade the other way after a CHoCH, on the pullback into the FVG the displacement left. Stop beyond the
  sweep extreme plus `stop_buffer_pct` (room for a second push). Target: the nearest untaken liquidity on the other
  side. NSE cash delivery cannot short, so a swept high is a "don't buy / take profits" signal, not a short.
* breakout → wait for the retest of the old level that holds (a rejection candle closing back beyond it). Entry
  at that close, stop below the retest low (inside the old range) minus the buffer, target the next untaken pool
  beyond (the next HTF high).
"""
from __future__ import annotations

from datetime import datetime, time, timedelta, timezone

from pydantic import BaseModel, Field

from app.analysis.candles import measure
from app.analysis.fvg import Fvg
from app.analysis.liquidity import LiquidityResult, Pool
from app.analysis.premium_discount import PdRange, half_of, location_at
from app.analysis.structure import StructureResult
from app.core.models import Candle

IST = timezone(timedelta(hours=5, minutes=30))


class BreakParams(BaseModel):
    close_body_pct: float = Field(0.5, ge=0, le=1, description="Close sign: a body at least this share of the range counts as a strong close beyond.")
    close_beyond_pct: float = Field(0.1, ge=0, le=5, description="Close sign: close at least this % beyond the level to count as 'clearly' beyond.")
    follow_candles: int = Field(3, ge=1, le=10, description="Follow-through window: candles after the break (video: 1-3).")
    retest_tolerance_pct: float = Field(0.2, ge=0, le=5, description="A low within this % of the old level counts as a retest.")
    displacement_ranges: float = Field(1.5, ge=0.5, le=10, description="Displacement: a candle range at least this many average ranges with a strong body.")
    displacement_window: int = Field(3, ge=1, le=10, description="Candles from the break in which displacement is looked for.")
    absorption_volume: float = Field(1.5, ge=1, le=10, description="Absorption: volume at least this x average with a small body (little progress).")
    confirm_volume: float = Field(1.2, ge=1, le=10, description="Volume confirms a displacement at this x average.")
    deep_premium_pct: float = Field(75, ge=50, le=100, description="Context: a break up above this % of the impulse range is 'deep premium' (mirrored below).")
    launch_lookback: int = Field(10, ge=2, le=50, description="Context: the lowest low in this many candles before a break up must be in discount to 'launch from discount'.")
    open_minutes: int = Field(15, ge=0, le=120, description="Timing (intraday): a break in the first minutes after 9:15 leans sweep.")
    spike_ranges: float = Field(2.5, ge=1, le=20, description="Timing: a break candle this many average ranges wide with 2x volume is a news-style spike.")
    majority: int = Field(3, ge=2, le=5, description="Signs needed one way for a verdict (video: 'mostly').")
    max_opposing: int = Field(1, ge=0, le=3, description="At most this many signs the other way; more = mixed, pass.")
    choch_window: int = Field(10, ge=1, le=50, description="Sweep setup: a CHoCH the other way within this many candles of the sweep.")
    retest_window: int = Field(10, ge=1, le=50, description="Breakout setup: the retest must come within this many candles.")
    stop_buffer_pct: float = Field(0.1, ge=0, le=3, description="Stop this % beyond the sweep extreme / retest low (room for a second push).")
    min_rr: float = Field(2.5, ge=0.5, le=20, description="Setups at or above this reward:risk are flagged (video examples: 2.8 and 3.8).")
    avg_lookback: int = Field(20, ge=5, le=100, description="Candles for the average range and volume.")


class Sign(BaseModel):
    key: str  # "close" | "follow_through" | "displacement" | "context" | "timing"
    lean: str  # "rejection" | "acceptance" | "neutral" | "pending"
    detail: str


class BreakSetup(BaseModel):
    kind: str  # "sweep_reversal" | "retest"
    direction: str  # trade direction
    state: str  # "waiting_choch" | "waiting_fvg" | "waiting_retest" | "entry" | "missed"
    entry_index: int | None = None
    entry: float | None = None
    stop: float | None = None
    target: float | None = None
    target_source: str | None = None
    rr: float | None = None
    meets_rr: bool = False
    outcome: str = "open"  # "open" | "target" | "stopped"
    outcome_index: int | None = None
    result_r: float | None = None
    cash_note: str | None = None  # NSE delivery: bearish setups are exits / no-buy signals
    note: str = ""


class Break(BaseModel):
    id: int
    pool_id: int
    pool_kind: str  # "swing" | "equal"
    side: str  # "up" (took buy-side liquidity above a high) | "down"
    level: float
    index: int  # the break candle
    ts: datetime
    extreme: float  # furthest price beyond the level in the follow-through window
    signs: list[Sign]
    rejection: int
    acceptance: int
    verdict: str  # "sweep" | "breakout" | "mixed" | "developing"
    plan: str
    known_index: int  # candle at which the verdict was final (break + follow-through)
    setup: BreakSetup | None = None
    mistakes: list[str] = []


class BreakResult(BaseModel):
    breaks: list[Break]
    checklist: list[str]
    mistakes: list[str]


CHECKLIST = [
    "Did the candle close clearly beyond the level, or just wick through?",
    "Did the next 1–3 candles follow through or snap back inside?",
    "Which way is the displacement: with the break or against it?",
    "Does the break align with the higher-timeframe trend and premium / discount?",
    "Did it happen right at the open (a gap) or on a news spike?",
]
MISTAKES = [
    "Entering on the breakout candle: the least information and the worst price.",
    "Assuming every break is a sweep and fading real trends.",
    "Judging closes on too small a timeframe: use 15m or higher (Daily / 4H for swing), lower only to refine the entry.",
    "Putting the stop right on the sweep wick without a small buffer for a second push.",
]


def _avg(vals: list[float]) -> float:
    return sum(vals) / len(vals) if vals else 0.0


def _beyond(price: float, level: float, up: bool) -> bool:
    return price > level if up else price < level


def classify(candles: list[Candle], pool: Pool, b: int, interval_minutes: int, fvgs: list[Fvg], ext: StructureResult,
             trend_at, pd_ranges: list[PdRange] | None, eq_pct: float, p: BreakParams) -> tuple[list[Sign], float, int]:
    up = pool.side == "buy_side"
    lvl = pool.level
    c = candles[b]
    m = measure(c)
    w = candles[max(0, b - p.avg_lookback):b] or [c]
    avg_rng = _avg([x.high - x.low for x in w]) or 1e-9
    avg_vol = _avg([x.volume for x in w]) or 1e-9
    n = len(candles)
    end = min(n - 1, b + p.follow_candles)
    window = candles[b + 1:end + 1]
    extreme = max([c.high] + [x.high for x in window]) if up else min([c.low] + [x.low for x in window])
    word = "above" if up else "below"
    inside = "below" if up else "above"

    # 1. Close
    clear = abs(c.close - lvl) / lvl * 100 >= p.close_beyond_pct
    if not _beyond(c.close, lvl, up):
        wick = m["upper_wick_pct"] if up else m["lower_wick_pct"]
        s1 = Sign(key="close", lean="rejection", detail=f"Wicked {word} {lvl:,.2f} to {(c.high if up else c.low):,.2f} and closed back {inside} at {c.close:,.2f} ({wick:.0%} wick).")
    elif clear and m["body_pct"] >= p.close_body_pct and m["direction"] == ("bullish" if up else "bearish"):
        s1 = Sign(key="close", lean="acceptance", detail=f"Strong body ({m['body_pct']:.0%}) closed clearly {word} at {c.close:,.2f}.")
    else:
        s1 = Sign(key="close", lean="neutral", detail=f"Closed {word} at {c.close:,.2f} but without a strong body or not clearly beyond.")

    # 2. Follow-through
    back = next((b + 1 + k for k, x in enumerate(window) if not _beyond(x.close, lvl, up)), None)
    tol = lvl * p.retest_tolerance_pct / 100
    retest = next((x for x in window if (x.low <= lvl + tol if up else x.high >= lvl - tol) and _beyond(x.close, lvl, up)), None)
    if not _beyond(c.close, lvl, up):  # the break candle itself closed back inside
        if not window:
            s2 = Sign(key="follow_through", lean="pending", detail=f"0 of {p.follow_candles} candles so far.")
        elif any(_beyond(x.close, lvl, up) for x in window):
            s2 = Sign(key="follow_through", lean="neutral", detail=f"Closed back inside, then closed {word} again.")
        else:
            s2 = Sign(key="follow_through", lean="rejection", detail=f"Stayed back {inside} the level ({len(window)} candle(s)): no follow-through.")
    elif back is not None:
        s2 = Sign(key="follow_through", lean="rejection", detail=f"Snapped back {inside} the level {back - b} candle(s) later.")
    elif len(window) < p.follow_candles:
        s2 = Sign(key="follow_through", lean="pending", detail=f"Holding {word} so far ({len(window)} of {p.follow_candles} candles).")
    else:
        s2 = Sign(key="follow_through", lean="acceptance",
                  detail=(f"Held {word} for {p.follow_candles} candles" + (", retested the level and held (old resistance now support)." if retest and up
                          else ", retested the level and held (old support now resistance)." if retest else ".")))

    # 3. Displacement and volume
    dw = candles[b:min(n, b + p.displacement_window + 1)]
    lean3, d3 = "neutral", "No displacement candle yet."
    for k, x in enumerate(dw):
        mx = measure(x)
        if mx["range"] >= p.displacement_ranges * avg_rng and mx["body_pct"] >= 0.5:
            with_break = mx["direction"] == ("bullish" if up else "bearish")
            gap = [g for g in fvgs if g.index == b + k and g.direction == mx["direction"]]
            vr = x.volume / avg_vol
            if with_break:
                lean3, d3 = "acceptance", (f"Displacement with the break ({mx['range'] / avg_rng:.1f} avg ranges)"
                                          + (", leaving an FVG" if gap else "") + (f", volume {vr:.1f}x confirms." if vr >= p.confirm_volume else "."))
            else:
                lean3, d3 = "rejection", (f"Displacement against the break ({mx['range'] / avg_rng:.1f} avg ranges)"
                                          + (", leaving an opposing FVG." if gap else "."))
            break
    if lean3 == "neutral":
        vr = c.volume / avg_vol
        if vr >= p.absorption_volume and m["body_pct"] < 0.3:
            lean3, d3 = "rejection", f"Absorption: volume {vr:.1f}x average with little progress (body {m['body_pct']:.0%})."
    s3 = Sign(key="displacement", lean=lean3, detail=d3)

    # 4. Context
    ht = trend_at(c.ts) if trend_at else None
    ht = ht or ext.trend_by_bar[b]
    rej, acc = [], []
    if ht in ("bullish", "bearish"):
        (acc if ht == ("bullish" if up else "bearish") else rej).append(f"{'with' if ht == ('bullish' if up else 'bearish') else 'against'} the {ht} higher timeframe")
    rng = location_at(candles, pd_ranges, b, eq_pct) if pd_ranges else None
    if rng:
        pos, _ = half_of(c.close if _beyond(c.close, lvl, up) else lvl, rng.low, rng.high, eq_pct)
        if (pos >= p.deep_premium_pct) if up else (pos <= 100 - p.deep_premium_pct):
            rej.append(f"deep in {'premium' if up else 'discount'} ({pos:.0f}% of the range)")
        lb = candles[max(0, b - p.launch_lookback):b]
        if lb:
            origin = min(x.low for x in lb) if up else max(x.high for x in lb)
            opos, ohalf = half_of(origin, rng.low, rng.high, eq_pct)
            if ohalf == ("discount" if up else "premium"):
                acc.append(f"launched from {ohalf} ({origin:,.2f})")
    if pool.kind == "equal":
        rej.append(f"obvious bait ({pool.touches} equal {'highs' if up else 'lows'})")
    lean4 = "rejection" if len(rej) > len(acc) else "acceptance" if len(acc) > len(rej) else "neutral"
    s4 = Sign(key="context", lean=lean4, detail=("; ".join(rej + acc).capitalize() + ".") if rej or acc else "No higher-timeframe or range context.")

    # 5. Timing
    t = c.ts.astimezone(IST)
    gap = _beyond(c.open, lvl, up)
    spike = (c.high - c.low) >= p.spike_ranges * avg_rng and c.volume >= 2 * avg_vol
    pre = candles[max(0, b - 3):b]
    steady = len(pre) == 3 and all(((pre[k].close > pre[k - 1].close) if up else (pre[k].close < pre[k - 1].close)) for k in (1, 2))
    if interval_minutes <= 60 and t.time() < (datetime.combine(t.date(), time(9, 15)) + timedelta(minutes=p.open_minutes)).time():
        s5 = Sign(key="timing", lean="rejection", detail=f"Broke in the first {p.open_minutes} minutes of the NSE session (opening orders, thin book).")
    elif gap:
        s5 = Sign(key="timing", lean="rejection", detail=f"Gapped through the level at the open ({c.open:,.2f}): overnight news, not steady buying.")
    elif spike:
        s5 = Sign(key="timing", lean="rejection", detail=f"News-style spike: {(c.high - c.low) / avg_rng:.1f} avg ranges on {c.volume / avg_vol:.1f}x volume.")
    elif steady:
        s5 = Sign(key="timing", lean="acceptance", detail="Steady progress into the level over the last 3 candles.")
    else:
        s5 = Sign(key="timing", lean="neutral", detail="No open, gap or spike; no steady build-up either.")
    return [s1, s2, s3, s4, s5], extreme, end


def _target(pools: list[Pool], up_trade: bool, entry: float, k: int) -> tuple[float, str] | None:
    side = "buy_side" if up_trade else "sell_side"
    live = [pl for pl in pools if pl.side == side and pl.status != "merged" and pl.start_index <= k
            and (pl.end_index is None or pl.end_index > k) and (pl.level > entry if up_trade else pl.level < entry)]
    if not live:
        return None
    pl = min(live, key=lambda x: abs(x.level - entry))
    return pl.level, f"{'equal highs' if pl.kind == 'equal' and up_trade else 'equal lows' if pl.kind == 'equal' else pl.significance + ' swing ' + ('high' if up_trade else 'low')} {pl.level:,.2f}"


def _walk(candles: list[Candle], s: BreakSetup) -> None:
    if s.entry_index is None or s.stop is None or s.target is None:
        return
    bull = s.direction == "bullish"
    for k in range(s.entry_index + 1, len(candles)):
        x = candles[k]
        hs = x.low <= s.stop if bull else x.high >= s.stop
        hit = x.high >= s.target if bull else x.low <= s.target
        if hs or hit:
            s.outcome, s.outcome_index, s.result_r = ("stopped", k, -1.0) if hs else ("target", k, s.rr)
            return


def build_setup(candles: list[Candle], br: Break, internal: StructureResult, fvgs: list[Fvg], pools: list[Pool],
                p: BreakParams) -> BreakSetup | None:
    up = br.side == "up"
    n = len(candles)
    if br.verdict == "sweep":
        d = "bearish" if up else "bullish"
        bull = d == "bullish"
        s = BreakSetup(kind="sweep_reversal", direction=d, state="waiting_choch",
                       cash_note=None if bull else "Cash delivery can't short: treat a swept high as a reason not to buy, or to take profits.")
        ch = next((ev for ev in internal.events if ev.kind == "CHoCH" and ev.direction == d and br.index <= ev.index <= br.index + p.choch_window), None)
        if ch is None:
            s.note = f"Sweep of {br.level:,.2f}: wait for a CHoCH {'up' if bull else 'down'} within {p.choch_window} candles."
            if n - 1 > br.index + p.choch_window:
                s.state, s.note = "missed", f"No CHoCH {'up' if bull else 'down'} within {p.choch_window} candles of the sweep."
            return s
        g = next((g for g in fvgs if g.direction == d and br.index <= g.index <= ch.index + 1), None)
        if g is None:
            s.state, s.note = "missed", f"CHoCH at {ch.level:,.2f} but the displacement left no FVG to enter on."
            return s
        s.state = "waiting_fvg"
        edge = g.top if bull else g.bottom
        for k in range(max(g.known_index, ch.index) + 1, min(n, ch.index + p.choch_window + 1)):
            x = candles[k]
            if (x.low <= edge) if bull else (x.high >= edge):
                s.state, s.entry_index, s.entry = "entry", k, round(edge, 2)
                break
        stop = br.extreme * (1 - p.stop_buffer_pct / 100) if bull else br.extreme * (1 + p.stop_buffer_pct / 100)
        s.stop = round(stop, 2)
        ref = s.entry if s.entry is not None else edge
        tg = _target(pools, bull, ref, s.entry_index or ch.index)
        if tg:
            s.target, s.target_source = tg
        if s.entry is None:
            s.note = f"CHoCH {d} at {ch.level:,.2f}; wait for the pullback into the FVG {g.bottom:,.2f}–{g.top:,.2f}."
            if n - 1 > ch.index + p.choch_window:
                s.state, s.note = "missed", "Price never pulled back into the FVG."
    else:  # breakout
        d = "bullish" if up else "bearish"
        bull = d == "bullish"
        s = BreakSetup(kind="retest", direction=d, state="waiting_retest",
                       cash_note=None if bull else "Cash delivery can't short: a real breakdown means stay out or exit longs.")
        tol = br.level * p.retest_tolerance_pct / 100
        for k in range(br.index + 1, min(n, br.index + p.retest_window + 1)):
            x = candles[k]
            mx = measure(x)
            touched = (x.low <= br.level + tol) if bull else (x.high >= br.level - tol)
            rejects = mx["close_location"] >= 0.5 if bull else mx["close_location"] <= 0.5
            if touched and _beyond(x.close, br.level, bull) and rejects:
                s.state, s.entry_index, s.entry = "entry", k, x.close
                edge = x.low if bull else x.high
                s.stop = round(edge * (1 - p.stop_buffer_pct / 100) if bull else edge * (1 + p.stop_buffer_pct / 100), 2)
                break
            if touched and not _beyond(x.close, br.level, bull):
                s.state, s.note = "missed", f"The retest closed back {'below' if bull else 'above'} {br.level:,.2f}: the breakout failed."
                return s
        if s.entry is None:
            if n - 1 > br.index + p.retest_window:
                s.state, s.note = "missed", f"No retest within {p.retest_window} candles: don't chase."
            else:
                s.note = f"Breakout of {br.level:,.2f}: wait for a retest that holds. Don't buy the breakout candle."
            return s
        tg = _target(pools, bull, s.entry, s.entry_index)
        if tg:
            s.target, s.target_source = tg
    if s.entry is not None and s.stop is not None and s.target is not None and abs(s.entry - s.stop) > 0:
        s.rr = round(abs(s.target - s.entry) / abs(s.entry - s.stop), 2)
        s.meets_rr = s.rr >= p.min_rr
        s.note = (f"{'Long' if s.direction == 'bullish' else 'Short'} at {s.entry:,.2f}, stop {s.stop:,.2f}, target {s.target:,.2f} "
                  f"({s.target_source}) = {s.rr:.1f}R.")
        _walk(candles, s)
    elif s.entry is not None:
        s.note = f"Entry {s.entry:,.2f}, stop {s.stop:,.2f}: no untaken liquidity for a target."
    return s


def analyze_breaks(candles: list[Candle], interval_minutes: int, ext: StructureResult, internal: StructureResult,
                   liquidity: LiquidityResult, fvgs: list[Fvg], trend_at, pd_ranges: list[PdRange] | None,
                   eq_pct: float = 50, p: BreakParams | None = None) -> BreakResult:
    p = p or BreakParams()
    out: list[Break] = []
    for pool in liquidity.pools:
        if pool.status not in ("swept", "tapped", "broken") or pool.end_index is None:
            continue
        b = pool.end_index
        signs, extreme, end = classify(candles, pool, b, interval_minutes, fvgs, ext, trend_at, pd_ranges, eq_pct, p)
        rej = sum(s.lean == "rejection" for s in signs)
        acc = sum(s.lean == "acceptance" for s in signs)
        pending = any(s.lean == "pending" for s in signs)
        if rej >= p.majority and acc <= p.max_opposing:
            verdict = "sweep"
        elif acc >= p.majority and rej <= p.max_opposing and not pending:
            verdict = "breakout"
        elif pending:
            verdict = "developing"
        else:
            verdict = "mixed"
        up = pool.side == "buy_side"
        plan = {"sweep": f"Mostly rejection: a sweep. Enter {'short' if up else 'long'} only after a CHoCH, on the pullback into the FVG.",
                "breakout": "Mostly acceptance: a real breakout. Wait for the retest entry; never the breakout candle.",
                "mixed": "Mixed signals: pass (a coin flip with a spread).",
                "developing": "Follow-through not complete: the verdict can still change. Don't act on the break candle."}[verdict]
        br = Break(id=len(out), pool_id=pool.id, pool_kind=pool.kind, side="up" if up else "down", level=pool.level, index=b,
                   ts=candles[b].ts, extreme=round(extreme, 2), signs=signs, rejection=rej, acceptance=acc, verdict=verdict,
                   plan=plan, known_index=end)
        if verdict in ("sweep", "breakout"):
            br.setup = build_setup(candles, br, internal, fvgs, liquidity.pools, p)
        # The four mistakes, where they apply to this break.
        bc = candles[b]
        if verdict == "sweep":
            r = (bc.close - br.level) if up else (br.level - bc.close)
            br.mistakes.append(f"Buying the breakout candle at {bc.close:,.2f} would have been the trap: it {'snapped back' if r <= 0 else 'failed'} (mistake 1).")
            br.mistakes.append(f"A stop exactly at the sweep extreme {br.extreme:,.2f} has no room for a second push: add the {p.stop_buffer_pct:g}% buffer (mistake 4).")
        if verdict == "breakout":
            br.mistakes.append("Fading this as a sweep would be trading against accepted price (mistake 2).")
        if interval_minutes < 15:
            br.mistakes.append("Closes judged below 15m are noise: confirm on 15m or higher (mistake 3).")
        out.append(br)
    out.sort(key=lambda x: x.index)
    for k, br in enumerate(out):
        br.id = k
    return BreakResult(breaks=out, checklist=CHECKLIST, mistakes=MISTAKES)


def break_examples(equity: float = 1_000_000, risk_pct: float = 1.0, max_position_pct: float = 50) -> dict:
    """Video 28's two gold trades, shown as the video told them and as an NSE swing trade with the same R.

    NSE version: a ₹1,500 stock, Daily candles, cash delivery (long only), 1R = 1% of a ₹10 lakh account.
    Gold points are scaled x4 so a 1R stop (₹40) fits the position cap without shrinking the trade."""
    one_r = equity * risk_pct / 100
    cap = equity * max_position_pct / 100

    def row(entry, stop, target):
        risk = abs(entry - stop)
        sh = int(one_r // risk)
        sh = min(sh, int(cap // entry))
        rr = round(abs(target - entry) / risk, 1)
        return {"entry": entry, "stop": stop, "target": target, "risk_per_share": risk, "rr": rr, "shares": sh,
                "position": sh * entry, "risk_rupees": sh * risk, "win_rupees": round(sh * abs(target - entry), 2)}

    return {
        "examples": [
            {"title": "Example 1: liquidity sweep → reverse",
             "original": {"market": "Gold (XAUUSD), 15m, points", "direction": "short",
                          "story": ["Higher timeframe bearish; price in 4H premium.",
                                    "Obvious equal Asian-session highs at 4,100.",
                                    "At the London open price spikes to 4,106, then the 15m candle closes back below at 4,096 with a long upper wick.",
                                    "The next candle drops hard: CHoCH down, leaving a bearish FVG.",
                                    "Short on the pullback into the FVG at 4,098, stop 4,108 (above the 4,106 high + buffer), target 4,070 (Asian low)."],
                          "entry": 4098, "stop": 4108, "target": 4070, "rr": 2.8},
             "nse": {"market": "NSE stock at ₹1,500, Daily candles, cash delivery", "direction": "long",
                     "why_changed": "Delivery can't short, so the same lesson is shown the other way up: a sweep of lows, then a buy. No Asian / London sessions on NSE: the 'session open' is the 9:15 open, often a gap after results.",
                     "steps": ["Weekly trend up; the stock has pulled back into discount of its last up-leg.",
                               "Obvious equal lows at ₹1,500 (two clean daily lows): long traders' stops sit just below.",
                               "Results come out after hours. Next day it opens weak and dips to ₹1,476 in the first minutes, taking those stops.",
                               "The Daily candle closes back above at ₹1,516 with a long lower wick: rejection (signs 1 and 5).",
                               "The next day rallies strongly: CHoCH up, leaving a bullish FVG (displacement against the break: sign 3).",
                               "Buy the pullback into the FVG at ₹1,508. Stop ₹1,468: ₹8 below the ₹1,476 sweep low for a second push. Risk ₹40 a share.",
                               "Target ₹1,620, the equal highs above (untaken liquidity): ₹112 = 2.8R."],
                     **row(1508.0, 1468.0, 1620.0)}},
            {"title": "Example 2: real breakout → retest",
             "original": {"market": "Gold (XAUUSD), 15m, points", "direction": "long",
                          "story": ["Higher timeframe bullish; price pulled back into discount and built a range below 4,100.",
                                    "In the New York session a strong body breaks 4,100 and closes at 4,112 with almost no upper wick.",
                                    "It keeps going and leaves a bullish FVG 4,100–4,106.",
                                    "Price comes back to 4,100 and prints a bullish rejection candle.",
                                    "Buy the retest at 4,102, stop 4,092 (below the retest low, inside the old range), target 4,140 (next HTF high)."],
                          "entry": 4102, "stop": 4092, "target": 4140, "rr": 3.8},
             "nse": {"market": "NSE stock at ₹1,500, Daily candles, cash delivery", "direction": "long",
                     "why_changed": "Same trade with the stock's prices. Instead of the New York session, the break comes from steady buying through the day, not a gap at 9:15 or a news spike.",
                     "steps": ["Weekly trend up; the stock pulled back into discount and built a range under ₹1,500 resistance.",
                               "The breakout day climbs steadily (no gap at 9:15) and closes at ₹1,548 with a strong body and almost no upper wick (signs 1 and 5).",
                               "The next days hold above and leave a bullish FVG ₹1,500–₹1,524 (signs 2 and 3).",
                               "Price comes back to ₹1,500 and prints a bullish rejection candle: old resistance is now support.",
                               "Buy the retest at ₹1,508. Stop ₹1,468, below the retest low back inside the old range. Risk ₹40 a share.",
                               "Target ₹1,660, the next higher-timeframe high: ₹152 = 3.8R.",
                               "Never buy the breakout day itself at ₹1,548: same target, a much wider stop, worse R."],
                     **row(1508.0, 1468.0, 1660.0)}},
        ],
        "one_r": one_r,
        "takeaway": "Never trade the break; trade the reaction to the break.",
        "breakout_candle_entry": {**row(1548.0, 1468.0, 1660.0),
                                  "note": "Buying the ₹1,548 breakout close with the same structural stop: 1.4R instead of 3.8R, and no proof yet that it holds."},
    }
