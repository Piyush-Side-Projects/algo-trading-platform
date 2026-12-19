"""Power of 3 / AMD (video 29): accumulation, manipulation, distribution inside one higher-timeframe candle.

A strong candle is usually built in three parts: a quiet range (accumulation), a push the wrong way that takes the
stops beyond that range (manipulation: the wick, the trap) and the real move (distribution: the body). The video
reads it inside a gold day with Asian / London / New York sessions. NSE has no such sessions and the user swing
trades, so the "AMD candle" here is the parent candle of the chart:

* Daily or 4H chart → the Weekly candle (accumulation = the first days of the week, `accum_candles`).
* 1H and below (intraday, secondary) → the Daily candle (accumulation = the first candles of the NSE session).

Each parent period gets:
1. Bias first (AMD says a fake move comes first, not which way the real one goes): higher-timeframe trend, where the
   period opens in the impulse range (discount = bullish, premium = bearish) and which side the nearest untaken
   liquidity pool sits on. At least `bias_votes` of the three must agree, else no bias, no trade.
2. The open rule: with a bullish bias the best buys are below the period open (inside the manipulation wick), with a
   bearish bias the best sells above it.
3. Phases: accumulation range (high / low of the first candles, "tight" if within `accum_max_ranges` average
   candle ranges); manipulation = the first trade beyond the range against the bias, confirmed when a candle closes
   back inside within `follow_candles` (accepted beyond for that long = a real opposing move: invalidated);
   distribution = an internal CHoCH in the bias direction and an FVG left by the displacement.
4. Setup: entry on the pullback into the FVG, stop beyond the manipulation extreme + `stop_buffer_pct`, target the
   opposing liquidity (the previous period's high / low, else the nearest untaken pool), with R.
5. The parent candle's shape afterwards: bullish = open → low (wick, trap) → high → close near the high.
Never trade inside accumulation or the manipulation move itself.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from pydantic import BaseModel, Field

from app.analysis.fvg import Fvg
from app.analysis.liquidity import Pool
from app.analysis.premium_discount import PdRange, half_of, location_at
from app.analysis.structure import StructureResult
from app.core.models import Candle

IST = timezone(timedelta(hours=5, minutes=30))


class AmdParams(BaseModel):
    accum_candles: int = Field(0, ge=0, le=20, description="Candles at the start of each period that form the accumulation range (0 = auto: 2 on Daily, 3 on 4H, 2 on 1H).")
    accum_max_ranges: float = Field(2.5, ge=0.5, le=10, description="Accumulation is 'tight' when its range is within this many average candle ranges.")
    bias_votes: int = Field(2, ge=1, le=3, description="Bias needs this many of the 3 reads to agree (HTF trend, premium / discount of the open, nearest liquidity).")
    follow_candles: int = Field(3, ge=1, le=10, description="Manipulation must close back inside the range within this many candles; held beyond that long = real move, invalidated.")
    confirm_window: int = Field(6, ge=1, le=30, description="Candles after the manipulation in which the CHoCH and FVG must appear.")
    entry_window: int = Field(6, ge=1, le=30, description="Candles after the FVG in which the pullback entry must come.")
    stop_buffer_pct: float = Field(0.1, ge=0, le=3, description="Stop this % beyond the manipulation extreme.")
    min_rr: float = Field(3.0, ge=0.5, le=20, description="Setups at or above this reward:risk are flagged (video: better than 1:3).")
    wick_min_pct: float = Field(0.2, ge=0, le=1, description="Candle read: the manipulation wick is at least this share of the range for a clean AMD candle.")
    close_zone_pct: float = Field(0.3, ge=0, le=1, description="Candle read: the close is within this share of the range from the extreme (close near the high / low).")
    avg_lookback: int = Field(20, ge=5, le=100, description="Candles for the average candle range.")


class CandleRead(BaseModel):
    open: float
    high: float
    low: float
    close: float
    direction: str  # "bullish" | "bearish" | "neutral"
    wick: float  # manipulation wick: open - low for a bullish candle, high - open for a bearish one
    wick_pct: float
    body_pct: float
    clean: bool  # wick big enough and close near the extreme
    path: str  # "open → low → high → close" etc.
    note: str


class AmdPeriod(BaseModel):
    key: str  # "2026-W14" or "2026-04-02"
    start_index: int
    end_index: int  # last candle of the period so far
    complete: bool
    open: float
    bias: str  # "bullish" | "bearish" | "none"
    bias_reasons: list[str]
    accum_high: float
    accum_low: float
    accum_end: int  # last accumulation candle
    accum_tight: bool
    accum_ratio: float  # range in average candle ranges
    manipulation_index: int | None = None
    manipulation_extreme: float | None = None
    beyond_open: bool | None = None  # manipulation went below the open (bullish) / above it (bearish)
    back_inside_index: int | None = None
    choch_index: int | None = None
    fvg: list[float] | None = None  # [bottom, top]
    state: str  # "no_bias" | "accumulating" | "waiting_manipulation" | "manipulating" | "waiting_confirmation" | "waiting_entry" | "entry" | "invalidated" | "no_manipulation" | "missed"
    entry_index: int | None = None
    entry: float | None = None
    stop: float | None = None
    target: float | None = None
    target_source: str | None = None
    rr: float | None = None
    meets_rr: bool = False
    below_open: bool | None = None  # entry on the right side of the open (below for a buy)
    outcome: str = "open"  # "open" | "target" | "stopped"
    outcome_index: int | None = None
    result_r: float | None = None
    candle: CandleRead | None = None
    cash_note: str | None = None
    note: str = ""


class AmdResult(BaseModel):
    parent: str | None  # "1w" | "1d" | None (not applicable)
    periods: list[AmdPeriod]
    current: AmdPeriod | None
    plan: list[str]
    mistakes: list[str]


PLAN = [
    "Before the period: set the bias from higher-timeframe structure, premium / discount and the nearest obvious liquidity.",
    "Mark the period open (Weekly / Daily open) and the accumulation range high and low.",
    "Wait through accumulation: don't trade inside the range.",
    "Wait for the manipulation against your bias: a sweep below the range low / open on bullish weeks (above on bearish).",
    "Wait for confirmation: a close back inside the range, a CHoCH and an FVG.",
    "Enter on the pullback into the FVG, stop beyond the manipulation extreme, target the opposing liquidity.",
]
MISTAKES = [
    "Trading the manipulation as the real move: selling the dip against a bullish bias makes you the liquidity.",
    "Trading inside accumulation: small wins and losses with no directional edge.",
    "Trading without a bias set beforehand: you can't tell a manipulation drop from a real down move.",
    "Expecting it every period: some weeks stay in a range or the 'manipulation' turns into the real move. Keep the stop beyond the manipulation extreme and accept the small loss.",
]
PARENT = {"1d": "1w", "4h": "1w", "1h": "1d", "15m": "1d", "5m": "1d", "1m": "1d"}
AUTO_ACCUM = {"1d": 2, "4h": 3, "1h": 2, "15m": 4, "5m": 6, "1m": 15}


def read_candle(o: float, h: float, lo: float, c: float, p: AmdParams) -> CandleRead:
    rng = h - lo
    if rng <= 0:
        return CandleRead(open=o, high=h, low=lo, close=c, direction="neutral", wick=0, wick_pct=0, body_pct=0, clean=False,
                          path="flat", note="No range.")
    bull = c > o
    d = "bullish" if bull else "bearish" if c < o else "neutral"
    wick = (o - lo) if bull else (h - o) if c < o else 0.0
    near = (h - c) / rng <= p.close_zone_pct if bull else (c - lo) / rng <= p.close_zone_pct
    clean = d != "neutral" and wick / rng >= p.wick_min_pct and near
    path = "open → low → high → close" if bull else "open → high → low → close" if c < o else "open → close"
    if d == "neutral":
        note = "Closed at the open: no real move."
    elif clean:
        note = (f"Clean AMD: the {'lower' if bull else 'upper'} wick ({wick / rng:.0%} of the range) was the trap, "
                f"the body ({abs(c - o) / rng:.0%}) the real move, closing near the {'high' if bull else 'low'}.")
    else:
        note = f"{d.capitalize()} candle without a clean AMD shape (wick {wick / rng:.0%}, close {'not ' if not near else ''}near the extreme)."
    return CandleRead(open=o, high=h, low=lo, close=c, direction=d, wick=round(wick, 2), wick_pct=round(wick / rng, 3),
                      body_pct=round(abs(c - o) / rng, 3), clean=clean, path=path, note=note)


def _key(ts: datetime, parent: str) -> str:
    t = ts.astimezone(IST)
    if parent == "1w":
        y, w, _ = t.isocalendar()
        return f"{y}-W{w:02d}"
    return t.date().isoformat()


def _bias(open_: float, k: int, candles: list[Candle], ext: StructureResult, trend_at, pd_ranges, eq_pct: float,
          pools: list[Pool], p: AmdParams) -> tuple[str, list[str]]:
    votes, why = [], []
    ht = (trend_at(candles[k].ts) if trend_at else None) or (ext.trend_by_bar[k - 1] if k > 0 else None)
    if ht in ("bullish", "bearish"):
        votes.append(ht)
        why.append(f"higher timeframe {ht}")
    rng = location_at(candles, pd_ranges, k - 1, eq_pct) if pd_ranges and k > 0 else None
    if rng:
        pos, half = half_of(open_, rng.low, rng.high, eq_pct)
        if half in ("discount", "premium"):
            votes.append("bullish" if half == "discount" else "bearish")
            why.append(f"opens in {half} ({pos:.0f}% of the range)")
    live = [pl for pl in pools if pl.status != "merged" and pl.start_index < k and (pl.end_index is None or pl.end_index >= k)]
    if live:
        near = min(live, key=lambda pl: abs(pl.level - open_))
        side = "bullish" if near.side == "buy_side" else "bearish"
        votes.append(side)
        why.append(f"nearest untaken liquidity {'above' if side == 'bullish' else 'below'} at {near.level:,.2f}")
    for d in ("bullish", "bearish"):
        if votes.count(d) >= p.bias_votes and votes.count(d) > len(votes) - votes.count(d):
            return d, why
    return "none", why or ["no higher-timeframe, range or liquidity read"]


def _walk(candles: list[Candle], per: AmdPeriod) -> None:
    bull = per.bias == "bullish"
    for k in range(per.entry_index + 1, len(candles)):
        x = candles[k]
        hs = x.low <= per.stop if bull else x.high >= per.stop
        hit = x.high >= per.target if bull else x.low <= per.target
        if hs or hit:
            per.outcome, per.outcome_index, per.result_r = ("stopped", k, -1.0) if hs else ("target", k, per.rr)
            return


def analyze_amd(candles: list[Candle], interval: str, ext: StructureResult, internal: StructureResult, fvgs: list[Fvg],
                pools: list[Pool], trend_at, pd_ranges: list[PdRange] | None, eq_pct: float = 50,
                p: AmdParams | None = None) -> AmdResult:
    p = p or AmdParams()
    parent = PARENT.get(interval)
    if parent is None or not candles:
        return AmdResult(parent=None, periods=[], current=None, plan=PLAN, mistakes=MISTAKES)
    n_acc = p.accum_candles or AUTO_ACCUM.get(interval, 2)
    groups: list[tuple[str, int, int]] = []
    for i, c in enumerate(candles):
        key = _key(c.ts, parent)
        if groups and groups[-1][0] == key:
            groups[-1] = (key, groups[-1][1], i)
        else:
            groups.append((key, i, i))
    out: list[AmdPeriod] = []
    for gi, (key, s, e) in enumerate(groups):
        complete = gi < len(groups) - 1
        if gi == 0 and s == 0 and len(groups) > 1 and (e - s + 1) < n_acc + 1:
            continue  # a partial first period at the left edge of the data
        open_ = candles[s].open
        acc_end = min(e, s + n_acc - 1)
        acc = candles[s:acc_end + 1]
        ah, al = max(x.high for x in acc), min(x.low for x in acc)
        w = candles[max(0, s - p.avg_lookback):s] or acc
        avg_rng = sum(x.high - x.low for x in w) / len(w) or 1e-9
        ratio = (ah - al) / avg_rng
        bias, why = _bias(open_, s, candles, ext, trend_at, pd_ranges, eq_pct, pools, p)
        per = AmdPeriod(key=key, start_index=s, end_index=e, complete=complete, open=open_, bias=bias, bias_reasons=why,
                        accum_high=ah, accum_low=al, accum_end=acc_end, accum_tight=ratio <= p.accum_max_ranges,
                        accum_ratio=round(ratio, 2), state="no_bias")
        pc = candles[s:e + 1]
        per.candle = read_candle(open_, max(x.high for x in pc), min(x.low for x in pc), candles[e].close, p) if complete else None
        if bias == "none":
            per.note = "No clear bias (" + "; ".join(why) + "): AMD tells you a fake move comes first, not the direction. No trade."
            out.append(per)
            continue
        bull = bias == "bullish"
        per.cash_note = None if bull else "Cash delivery can't short: on a bearish week, the manipulation rally is a place to take profits or not buy."
        if e <= acc_end:
            per.state, per.note = "accumulating", f"Accumulation {al:,.2f}–{ah:,.2f}: mark it, don't trade inside it."
            out.append(per)
            continue
        # Manipulation: the first trade beyond the range against the bias.
        m = None
        for k in range(acc_end + 1, e + 1):
            x = candles[k]
            if (x.low < al) if bull else (x.high > ah):
                m = k
                break
            if (x.close > ah) if bull else (x.close < al):
                per.state, per.note = "no_manipulation", f"Broke {'up' if bull else 'down'} out of the range without a manipulation first: don't chase."
                break
        if per.state == "no_manipulation":
            out.append(per)
            continue
        if m is None:
            per.state = "waiting_manipulation"
            per.note = (f"Bias {bias}: wait for a push {'below' if bull else 'above'} {al if bull else ah:,.2f} "
                        f"(and the open {open_:,.2f}) that fails.")
            out.append(per)
            continue
        per.manipulation_index = m
        back = None
        held = 0
        ext_px = candles[m].low if bull else candles[m].high
        for k in range(m, min(len(candles), m + p.follow_candles + 1)):
            x = candles[k]
            ext_px = min(ext_px, x.low) if bull else max(ext_px, x.high)
            if (x.close >= al) if bull else (x.close <= ah):
                back = k
                break
            held += 1
        per.manipulation_extreme = round(ext_px, 2)
        per.beyond_open = ext_px < open_ if bull else ext_px > open_
        if back is None:
            if held >= p.follow_candles:
                per.state, per.note = "invalidated", (f"Price was accepted {'below' if bull else 'above'} the range for {held} candles: "
                                                      "that was the real move, not manipulation. Bias wrong this time.")
            else:
                per.state, per.note = "manipulating", f"Swept {'below' if bull else 'above'} the range to {ext_px:,.2f}: wait for a close back inside."
            out.append(per)
            continue
        per.back_inside_index = back
        # Distribution: internal CHoCH in the bias direction and an FVG from the displacement.
        d = "bullish" if bull else "bearish"
        ch = next((ev for ev in internal.events if ev.kind in ("CHoCH", "BOS") and ev.direction == d and m <= ev.index <= m + p.confirm_window), None)
        g = next((g for g in fvgs if g.direction == d and m <= g.index <= m + p.confirm_window), None)
        if ch:
            per.choch_index = ch.index
        if g:
            per.fvg = [g.bottom, g.top]
        if not (ch and g):
            last = len(candles) - 1
            if last > m + p.confirm_window:
                per.state, per.note = "missed", "Closed back inside, but no CHoCH and FVG followed: no confirmation, no trade."
            else:
                per.state, per.note = "waiting_confirmation", "Closed back inside: wait for a CHoCH and an FVG in the bias direction."
            out.append(per)
            continue
        edge = g.top if bull else g.bottom
        start = max(g.known_index, ch.index) + 1
        for k in range(start, min(len(candles), start + p.entry_window)):
            x = candles[k]
            if (x.low <= edge) if bull else (x.high >= edge):
                per.entry_index, per.entry = k, round(edge, 2)
                break
        stop = ext_px * (1 - p.stop_buffer_pct / 100) if bull else ext_px * (1 + p.stop_buffer_pct / 100)
        per.stop = round(stop, 2)
        # Target: the previous period's high (low), else the nearest untaken pool beyond the entry.
        ref = per.entry if per.entry is not None else edge
        prev = out[-1] if out and out[-1].end_index == s - 1 else None
        if prev is None and gi > 0:
            ps, pe = groups[gi - 1][1], groups[gi - 1][2]
            ph, pl_ = max(x.high for x in candles[ps:pe + 1]), min(x.low for x in candles[ps:pe + 1])
        elif prev is not None:
            ph, pl_ = max(x.high for x in candles[prev.start_index:prev.end_index + 1]), min(x.low for x in candles[prev.start_index:prev.end_index + 1])
        else:
            ph = pl_ = None
        word = "week" if parent == "1w" else "day"
        if bull and ph is not None and ph > ref:
            per.target, per.target_source = ph, f"previous {word}'s high {ph:,.2f}"
        elif not bull and pl_ is not None and pl_ < ref:
            per.target, per.target_source = pl_, f"previous {word}'s low {pl_:,.2f}"
        else:
            kk = per.entry_index or ch.index
            live = [pl for pl in pools if pl.side == ("buy_side" if bull else "sell_side") and pl.status != "merged" and pl.start_index <= kk
                    and (pl.end_index is None or pl.end_index > kk) and (pl.level > ref if bull else pl.level < ref)]
            if live:
                pl = min(live, key=lambda x: abs(x.level - ref))
                per.target, per.target_source = pl.level, f"untaken liquidity {pl.level:,.2f}"
        if per.entry is None:
            last = len(candles) - 1
            per.state = "missed" if last >= start + p.entry_window else "waiting_entry"
            per.note = ("Price never pulled back into the FVG: don't chase the distribution." if per.state == "missed"
                        else f"Confirmed: wait for the pullback into the FVG {g.bottom:,.2f}–{g.top:,.2f}.")
            out.append(per)
            continue
        per.state = "entry"
        per.below_open = per.entry < open_ if bull else per.entry > open_
        if per.target is not None and abs(per.entry - per.stop) > 0:
            per.rr = round(abs(per.target - per.entry) / abs(per.entry - per.stop), 2)
            per.meets_rr = per.rr >= p.min_rr
            _walk(candles, per)
        per.note = (f"{'Buy' if bull else 'Sell'} {per.entry:,.2f} in the FVG, stop {per.stop:,.2f} beyond the manipulation "
                    f"{'low' if bull else 'high'} {ext_px:,.2f}" + (f", target {per.target_source} = {per.rr:.1f}R." if per.rr else ", no target found.")
                    + ("" if per.below_open else f" Entry is {'above' if bull else 'below'} the open {open_:,.2f}: lower probability."))
        out.append(per)
    cur = out[-1] if out and not out[-1].complete else None
    return AmdResult(parent=parent, periods=out, current=cur, plan=PLAN, mistakes=MISTAKES)


def amd_example(equity: float = 1_000_000, risk_pct: float = 1.0, max_position_pct: float = 50) -> dict:
    """The video's gold day, then the same lesson on an NSE stock's Weekly candle (Daily chart, delivery, INR).
    NSE prices = ₹1,500 + (gold − 4,120) × 2.5, so the R is unchanged (3.3R) and 1R fits the position cap."""
    one_r = equity * risk_pct / 100
    entry, stop, target = 1492.5, 1452.5, 1625.0
    risk = entry - stop
    shares = min(int(one_r // risk), int(equity * max_position_pct / 100 // entry))
    rr = round((target - entry) / risk, 2)
    return {
        "original": {"market": "Gold (XAUUSD), one day, 15m entries, points",
                     "story": ["Higher timeframe bullish; 4H pulled back into discount; untouched previous day's high at 4,170.",
                               "Accumulation: the day opens at 4,120; the Asian session ranges 4,112–4,126.",
                               "Manipulation: at the London open price drops below the Asian low to 4,104, below the daily open.",
                               "Confirmation: the 15m candle closes back inside at 4,114; strong bullish displacement, a 15m CHoCH and an FVG 4,115–4,119.",
                               "Buy the pullback into the FVG at 4,117, stop 4,101 (16 points), target 4,170 (53 points) = 3.3R.",
                               "Price runs past 4,170; the day closes at 4,165: a clean lower wick and a strong bullish body."],
                     "entry": 4117, "stop": 4101, "target": 4170, "rr": round(53 / 16, 2)},
        "nse": {"market": "NSE stock, Weekly candle read on the Daily chart, cash delivery (long only)",
                "why_changed": ("NSE has no Asian / London / New York sessions and you swing trade, so the AMD candle is the week: "
                                "Monday–Tuesday is the accumulation, a midweek dip is the manipulation, the rest of the week the distribution."),
                "steps": ["Before the week: Weekly trend up, the stock has pulled back into discount, and last week's high at ₹1,625 is untouched (buy stops above it). Bias: bullish.",
                          "Monday opens at ₹1,500: draw the weekly open line.",
                          "Monday–Tuesday: a quiet range between ₹1,480 and ₹1,515 (accumulation). Don't trade inside it.",
                          "Wednesday: weak global cues push it down to ₹1,460, below the range low and the weekly open, taking stops (manipulation). Don't sell this.",
                          "Wednesday closes back inside the range at ₹1,485 with a long lower wick; Thursday rallies hard: a CHoCH up and a bullish FVG at ₹1,487.50–1,497.50.",
                          f"Buy the pullback into the FVG at ₹1,492.50 (still below the weekly open). Stop ₹1,452.50, just under the ₹1,460 low. Risk ₹40 a share, {shares} shares.",
                          f"Target last week's high ₹1,625: ₹132.50 = {rr}R. Friday trades through it; the week closes at ₹1,612.50, a clean lower wick and a strong body."],
                "entry": entry, "stop": stop, "target": target, "rr": rr, "shares": shares, "position": shares * entry,
                "risk_rupees": shares * risk, "win_rupees": round(shares * (target - entry), 2)},
        "candle": {"open": 1500.0, "low": 1460.0, "high": 1630.0, "close": 1612.5,
                   "read": "Open ₹1,500 → low ₹1,460 (the wick, the trap) → high ₹1,630 → close ₹1,612.50 (the body, the real move)."},
        "one_r": one_r,
    }
