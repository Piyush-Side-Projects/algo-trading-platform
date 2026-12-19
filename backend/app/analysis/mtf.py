"""Multi-timeframe analysis (video 16): three tiers, one job each.

* Higher (context): bias only (bullish / bearish / ranging) plus key levels: recent swings, BOS levels,
  order blocks and fair value gaps. Never an entry.
* Medium (structure): the zone of interest, an order block or FVG on this tier (or the higher one).
  Never an entry.
* Lower (entry): only once price is inside a zone and shows micro-confirmation: a lower-timeframe CHoCH or
  BOS in the trade direction, or a decisive rejection candle closing that way. Stop beyond the zone (or the
  sweep wick), target the next medium- or higher-timeframe swing, R:R flagged at 1:3 or better.

All three tiers are built from ONE base series (the lowest timeframe), so their prices line up. Each tier
only sees the higher tiers' candles that had closed by its own candle's close (no look-ahead).

NSE has no native 4H candle. Here a 4H candle is one of two session blocks, 9:15 to `four_hour_split`
(13:15) and the split to 15:30, so a Daily is only two 4H candles. That is a setting awaiting Piyush's
confirmation. Analysis only: nothing here places an order, and outcomes are hypothetical.
"""
from __future__ import annotations

import bisect
import statistics
from datetime import date, datetime, timedelta, timezone

from pydantic import BaseModel, Field

from app.analysis.pipeline import AnalysisRequest, AnalysisResult, build_analysis
from app.core.models import Candle

IST = timezone(timedelta(hours=5, minutes=30))
OPEN_MIN, CLOSE_MIN = 9 * 60 + 15, 15 * 60 + 30
MINUTES = {"5m": 5, "15m": 15, "1h": 60}  # session-aligned intraday buckets from 9:15
ORDER = ["5m", "15m", "1h", "4h", "1d", "1w"]
PROVIDER = ["5m", "15m", "1h"]  # intervals the data provider serves on NSE hours
ALIGN_STEP = {"5m": timedelta(minutes=5), "15m": timedelta(minutes=15), "1h": timedelta(hours=1),
              "4h": timedelta(hours=4), "1d": timedelta(days=1), "1w": timedelta(days=7)}

PRESETS = {  # video 16's table; the lower tier has two choices where the video gives two
    "swing": (("1w", "1d", "4h"), ["4h"]),
    "intraday": (("1d", "4h", "1h"), ["1h", "15m"]),
    "scalp": (("4h", "1h", "15m"), ["15m", "5m"]),
}


class MtfParams(BaseModel):
    four_hour_split: int = Field(1315, ge=1000, le=1500, description=(
        "NSE 4H candles = two session blocks: 9:15 to this time and this time to 15:30 (24h HHMM, IST)."))
    ratio_min: float = Field(4.0, ge=1, le=20, description="Lowest healthy ratio between tiers (video: 4x).")
    ratio_max: float = Field(6.0, ge=1, le=50, description="Highest healthy ratio between tiers (video: 6x).")
    use_order_blocks: int = Field(1, ge=0, le=1, description="1 = valid order blocks are zones of interest.")
    use_fvgs: int = Field(1, ge=0, le=1, description="1 = fair value gaps are zones of interest.")
    use_higher_zones: int = Field(1, ge=0, le=1, description="1 = higher-tier zones count too, not only medium-tier ones.")
    confirm_window: int = Field(12, ge=1, le=100, description=(
        "Lower-tier candles after price first enters a zone in which a confirmation must appear."))
    rejection_close: float = Field(0.67, ge=0.5, le=1, description=(
        "Rejection candle: closes in the trade direction with its close at least this far up (long) its range."))
    stop_buffer_pct: float = Field(0.05, ge=0, le=2, description="Stop this % beyond the zone / sweep wick.")
    min_rr: float = Field(3.0, ge=0.5, le=20, description="Risk:reward at or above this is flagged (video: 1:3).")
    require_alignment: int = Field(1, ge=0, le=1, description=(
        "1 = only setups where the higher and medium tiers agree with the trade are taken; others are listed as skipped."))
    target_min_strength: int = Field(3, ge=1, le=20, description=(
        "Targets use only medium/higher swings held at least this many candles each side (3 = intermediate or major)."))
    key_levels: int = Field(3, ge=1, le=10, description="Recent higher-tier swing highs and lows to mark.")


class TierCandles(BaseModel):
    interval: str
    candles: list[Candle]
    ends: list[datetime]  # when each candle closes (the next tier down may use it from then)


class Ratio(BaseModel):
    upper: str
    lower: str
    ratio: float  # median count of lower candles per upper candle, on NSE hours
    ok: bool
    note: str


class KeyLevel(BaseModel):
    tier: str  # "higher" | "medium"
    kind: str  # "swing_high" | "swing_low" | "BOS" | "OB" | "FVG"
    direction: str | None = None
    top: float
    bottom: float
    ts: datetime
    label: str


class Zone(BaseModel):
    id: int
    tier: str  # "medium" | "higher"
    kind: str  # "OB" | "FVG"
    direction: str
    top: float
    bottom: float
    ts: datetime  # where the zone starts
    known_ts: datetime  # when the tier's candle that completed it closed
    invalidated_ts: datetime | None = None


class MtfSetup(BaseModel):
    zone_id: int
    direction: str
    touch_index: int  # lower-tier candle that first entered the zone
    entry_index: int
    entry_ts: datetime
    confirmation: str  # "LTF CHoCH" | "LTF BOS" | "rejection candle"
    entry: float
    stop: float
    target: float | None = None
    target_source: str | None = None
    rr: float | None = None
    higher_target: float | None = None  # next significant higher-tier swing, as a second target
    higher_rr: float | None = None
    meets_rr: bool = False
    higher_bias: str | None = None
    medium_trend: str | None = None
    score: int  # 0-3: higher agrees, medium agrees, lower confirmed
    alignment: str  # "aligned" | "partial" | "against"
    status: str  # "taken" | "skipped"
    outcome: str = "open"  # "target" | "stopped" | "open" (hypothetical)
    outcome_index: int | None = None
    result_r: float | None = None
    note: str = ""


class Current(BaseModel):
    higher_bias: str | None
    medium_trend: str | None
    lower_trend: str
    score: int  # tiers agreeing with the higher bias (0 when it is ranging)
    warning: str | None = None
    in_zone: list[int] = []  # zones the last lower candle is inside


class MtfResult(BaseModel):
    preset: str
    tiers: list[str]  # higher, medium, lower
    four_hour_note: str
    ratios: list[Ratio]
    higher: AnalysisResult
    medium: AnalysisResult
    lower: AnalysisResult
    key_levels: list[KeyLevel]
    zones: list[Zone]
    setups: list[MtfSetup]
    current: Current


# ---------- resampling on NSE hours ----------

def _ist(ts: datetime) -> datetime:
    return ts.astimezone(IST)


def _at(d: date, minutes: int) -> datetime:
    return datetime(d.year, d.month, d.day, minutes // 60, minutes % 60, tzinfo=IST).astimezone(timezone.utc)


def _bucket(ts: datetime, target: str, split_min: int) -> tuple:
    t = _ist(ts)
    m = t.hour * 60 + t.minute
    d = t.date()
    if target in MINUTES:
        return (d, (m - OPEN_MIN) // MINUTES[target])
    if target == "4h":
        return (d, 0 if m < split_min else 1)
    if target == "1d":
        return (d,)
    return (d - timedelta(days=d.weekday()),)


def _bucket_end(key: tuple, target: str, split_min: int) -> datetime:
    d = key[0]
    if target in MINUTES:
        return _at(d, min(OPEN_MIN + (key[1] + 1) * MINUTES[target], CLOSE_MIN))
    if target == "4h":
        return _at(d, split_min if key[1] == 0 else CLOSE_MIN)
    if target == "1d":
        return _at(d, CLOSE_MIN)
    return _at(d + timedelta(days=4), CLOSE_MIN)  # Friday close


def resample(base: list[Candle], target: str, four_hour_split: int = 1315) -> TierCandles:
    split_min = four_hour_split // 100 * 60 + four_hour_split % 100
    out: list[Candle] = []
    ends: list[datetime] = []
    key = None
    for c in base:
        k = _bucket(c.ts, target, split_min)
        if k != key:
            key = k
            out.append(c.model_copy())
            ends.append(_bucket_end(k, target, split_min))
        else:
            w = out[-1]
            out[-1] = w.model_copy(update={"high": max(w.high, c.high), "low": min(w.low, c.low),
                                           "close": c.close, "volume": w.volume + c.volume})
    return TierCandles(interval=target, candles=out, ends=ends)


def base_interval(tiers: tuple[str, str, str]) -> str:
    low = tiers[2]
    return low if low in PROVIDER else "1h"


def ratio_check(upper: TierCandles, lower: TierCandles, p: MtfParams) -> Ratio:
    counts: dict[int, int] = {}
    starts = [u.ts for u in upper.candles]
    for c in lower.candles:
        j = bisect.bisect_right(starts, c.ts) - 1
        if j >= 0:
            counts[j] = counts.get(j, 0) + 1
    full = list(counts.values())[1:-1] or list(counts.values()) or [1]  # ignore partial first/last buckets
    r = float(statistics.median(full))
    ok = p.ratio_min <= r <= p.ratio_max
    note = (f"{upper.interval} = about {r:g} x {lower.interval} on NSE hours"
            + ("." if ok else f", outside the video's {p.ratio_min:g}x to {p.ratio_max:g}x."))
    return Ratio(upper=upper.interval, lower=lower.interval, ratio=r, ok=ok, note=note)


# ---------- the three-tier read ----------

def _closed_index(ends: list[datetime], t: datetime) -> int:
    """Last candle of a tier that had closed by time t (-1 if none)."""
    return bisect.bisect_right(ends, t) - 1


def key_levels(h: AnalysisResult, n: int) -> list[KeyLevel]:
    out: list[KeyLevel] = []
    for kind in ("high", "low"):
        for s in [w for w in h.external.swings if w.kind == kind][-n:]:
            out.append(KeyLevel(tier="higher", kind=f"swing_{kind}", top=s.price, bottom=s.price, ts=s.ts,
                                label=f"H {s.label or ('SH' if kind == 'high' else 'SL')}"))
    for e in [e for e in h.external.events if e.kind == "BOS"][-2:]:
        out.append(KeyLevel(tier="higher", kind="BOS", direction=e.direction, top=e.level, bottom=e.level,
                            ts=e.swing_ts, label=f"H BOS{'+' if e.direction == 'bullish' else '−'}"))
    return out


def zones(h: AnalysisResult, hc: TierCandles, m: AnalysisResult, mc: TierCandles, p: MtfParams) -> list[Zone]:
    out: list[Zone] = []
    tiers = [("medium", m, mc)] + ([("higher", h, hc)] if p.use_higher_zones else [])
    for tier, a, tc in tiers:
        if p.use_order_blocks:
            for o in a.order_blocks:
                if not o.valid:
                    continue
                inv = tc.ends[o.invalidated_index] if o.invalidated_index is not None else None
                out.append(Zone(id=len(out), tier=tier, kind="OB", direction=o.direction, top=o.high, bottom=o.low,
                                ts=o.ts, known_ts=tc.ends[o.known_index], invalidated_ts=inv))
        if p.use_fvgs:
            for g in a.fvgs:
                inv = tc.ends[g.invalidated_index] if g.invalidated_index is not None else None
                out.append(Zone(id=len(out), tier=tier, kind="FVG", direction=g.direction, top=g.top, bottom=g.bottom,
                                ts=g.start_ts, known_ts=tc.ends[g.known_index], invalidated_ts=inv))
    return out


def _target(direction: str, entry: float, t: datetime, tiers: list[tuple[str, AnalysisResult, TierCandles]],
            min_strength: int, lower: list[Candle]):
    """Nearest significant medium/higher swing still ahead of price, confirmed by time t.

    `strength` keeps growing while a swing holds, so it is capped at what was visible at time t: the candles
    between the swing and the last tier candle closed by then. A swing that price has already traded through
    (on its own tier, or on the lower tier up to the entry) is spent liquidity, not a level ahead.
    """
    best = None
    bull = direction == "bullish"
    for name, a, tc in tiers:
        k = _closed_index(tc.ends, t)
        for s in a.external.swings:
            if s.confirmed_index > k or min(s.strength, k - s.index) < min_strength:
                continue
            if s.kind != ("high" if bull else "low") or (s.price <= entry if bull else s.price >= entry):
                continue
            later = tc.candles[s.index + 1:k + 1] + [c for c in lower if c.ts > s.ts]
            if any(c.high > s.price for c in later) if bull else any(c.low < s.price for c in later):
                continue
            if best is None or (s.price < best[0] if bull else s.price > best[0]):
                best = (s.price, f"{name} swing {s.kind}")
    return best


def find_setups(lo: AnalysisResult, lc: TierCandles, h: AnalysisResult, hc: TierCandles, m: AnalysisResult,
                mc: TierCandles, zs: list[Zone], p: MtfParams) -> list[MtfSetup]:
    cs = lc.candles
    ltf_events: dict[int, list[tuple[str, str]]] = {}
    for e in lo.external.events:
        ltf_events.setdefault(e.index, []).append((e.direction, f"LTF {e.kind}"))
    for e in lo.internal.events:
        if e.kind == "CHoCH":
            ltf_events.setdefault(e.index, []).append((e.direction, "LTF CHoCH"))
    out: list[MtfSetup] = []
    for z in zs:
        bull = z.direction == "bullish"
        start = next((i for i, e in enumerate(lc.ends) if e > z.known_ts), None)
        if start is None:
            continue
        touch = None
        for j in range(start, len(cs)):
            c, t = cs[j], lc.ends[j]
            if z.invalidated_ts is not None and t > z.invalidated_ts:
                break
            if (c.close < z.bottom) if bull else (c.close > z.top):
                break  # closed through the zone on the lower tier
            inside = c.low <= z.top and c.high >= z.bottom
            if touch is None:
                if not inside:
                    continue
                touch = j
            if j - touch >= p.confirm_window:
                break
            conf = next((name for d, name in ltf_events.get(j, []) if d == z.direction), None)
            rng = c.high - c.low
            loc = (c.close - c.low) / rng if rng > 0 else 0.5
            if conf is None and inside and ((c.close > c.open and loc >= p.rejection_close) if bull
                                            else (c.close < c.open and loc <= 1 - p.rejection_close)):
                conf = "rejection candle"
            if conf is None:
                continue
            out.append(_setup(z, touch, j, conf, lo, lc, h, hc, m, mc, p))
            break
    out.sort(key=lambda s: s.entry_index)
    return out


def _setup(z: Zone, touch: int, j: int, conf: str, lo: AnalysisResult, lc: TierCandles, h: AnalysisResult,
           hc: TierCandles, m: AnalysisResult, mc: TierCandles, p: MtfParams) -> MtfSetup:
    cs, t = lc.candles, lc.ends[j]
    bull = z.direction == "bullish"
    entry = cs[j].close
    wick = min(c.low for c in cs[touch:j + 1]) if bull else max(c.high for c in cs[touch:j + 1])
    edge = min(z.bottom, wick) if bull else max(z.top, wick)
    stop = edge * (1 - p.stop_buffer_pct / 100) if bull else edge * (1 + p.stop_buffer_pct / 100)
    risk = abs(entry - stop)
    tgt = _target(z.direction, entry, t, [("medium", m, mc), ("higher", h, hc)], p.target_min_strength, cs[:j + 1])
    rr = abs(tgt[0] - entry) / risk if tgt and risk > 0 else None
    ht = _target(z.direction, entry, t, [("higher", h, hc)], p.target_min_strength, cs[:j + 1])
    hrr = abs(ht[0] - entry) / risk if ht and risk > 0 and ht != tgt else None
    kh, km = _closed_index(hc.ends, t), _closed_index(mc.ends, t)
    hb = h.external.trend_by_bar[kh] if kh >= 0 else None
    mt = m.external.trend_by_bar[km] if km >= 0 else None
    score = int(hb == z.direction) + int(mt == z.direction) + 1
    opp = "bearish" if bull else "bullish"
    alignment = "aligned" if score == 3 else "against" if hb == opp and mt == opp else "partial"
    status = "taken" if score == 3 or not p.require_alignment else "skipped"
    s = MtfSetup(zone_id=z.id, direction=z.direction, touch_index=touch, entry_index=j, entry_ts=cs[j].ts,
                 confirmation=conf, entry=entry, stop=round(stop, 2), target=tgt[0] if tgt else None,
                 target_source=tgt[1] if tgt else None, rr=round(rr, 2) if rr is not None else None,
                 higher_target=ht[0] if hrr is not None else None, higher_rr=round(hrr, 2) if hrr is not None else None,
                 meets_rr=(rr is not None and rr >= p.min_rr) or (hrr is not None and hrr >= p.min_rr), higher_bias=hb, medium_trend=mt, score=score,
                 alignment=alignment, status=status)
    if tgt and risk > 0:
        for k in range(j + 1, len(cs)):
            c = cs[k]
            hit_stop = c.low <= stop if bull else c.high >= stop
            hit_tgt = c.high >= tgt[0] if bull else c.low <= tgt[0]
            if hit_stop or hit_tgt:  # both in one candle counts as stopped (conservative)
                s.outcome, s.outcome_index, s.result_r = ("stopped", k, -1.0) if hit_stop else ("target", k, s.rr)
                break
    side = "Long" if bull else "Short"
    s.note = (f"{side}: price entered the {z.tier} {z.kind} {z.bottom:,.2f}–{z.top:,.2f}, {conf} at {entry:,.2f}. "
              f"Stop {s.stop:,.2f} beyond the zone" + (" / sweep wick" if wick != (z.bottom if bull else z.top) and
                                                       (wick < z.bottom if bull else wick > z.top) else "")
              + (f", target {tgt[0]:,.2f} ({tgt[1]}), 1:{rr:.1f}" if tgt and rr is not None else ", no target level found")
              + (f"; higher-tier target {ht[0]:,.2f}, 1:{hrr:.1f}." if hrr is not None else "."))
    if alignment == "against":
        s.note += " Warning: the higher and medium tiers both point the other way."
    elif status == "skipped":
        s.note += " Skipped: the higher and medium tiers don't both agree."
    return s


def analyze_mtf(base: list[Candle], tiers: tuple[str, str, str], preset: str, req: AnalysisRequest,
                p: MtfParams, lower_bars: int) -> MtfResult:
    hi_i, md_i, lo_i = tiers
    hc, mc, lc = (resample(base, x, p.four_hour_split) for x in tiers)
    # Lower tier: the last `lower_bars` candles. Medium/higher: everything the base series covers, capped.
    cut = max(0, len(lc.candles) - lower_bars)
    lc = TierCandles(interval=lo_i, candles=lc.candles[cut:], ends=lc.ends[cut:])
    mcap = max(0, len(mc.candles) - 1500)
    mc = TierCandles(interval=md_i, candles=mc.candles[mcap:], ends=mc.ends[mcap:])
    sym = req.symbol.upper()
    h = build_analysis(sym, hi_i, hc.candles, req)
    m = build_analysis(sym, md_i, mc.candles, req, (hi_i, hc.candles, ALIGN_STEP[hi_i]))
    lo = build_analysis(sym, lo_i, lc.candles, req, (md_i, mc.candles, ALIGN_STEP[md_i]))
    zs = zones(h, hc, m, mc, p)
    setups = find_setups(lo, lc, h, hc, m, mc, zs, p)

    t = lc.ends[-1]
    kh, km = _closed_index(hc.ends, t), _closed_index(mc.ends, t)
    hb = h.external.trend_by_bar[kh] if kh >= 0 else None
    mt = m.external.trend_by_bar[km] if km >= 0 else None
    lt = lo.external.trend
    score = 0 if hb in (None, "ranging") else 1 + int(mt == hb) + int(lt == hb)
    warn = None
    if hb not in (None, "ranging") and mt == hb and lt not in (hb, "ranging"):
        warn = f"Lower tier is {lt} against {hb} higher and medium tiers: swimming against the dominant current."
    elif hb not in (None, "ranging") and mt not in (hb, "ranging", None):
        warn = f"Higher tier is {hb} but medium is {mt}: the top two disagree, so no lower-tier entries."
    last = lc.candles[-1]
    live = [z.id for z in zs if z.known_ts <= t and (z.invalidated_ts is None or z.invalidated_ts > t)
            and last.low <= z.top and last.high >= z.bottom]
    fh = "4h" in tiers
    note = (f"NSE 4H = two session blocks, 9:15–{p.four_hour_split // 100}:{p.four_hour_split % 100:02d} and "
            f"{p.four_hour_split // 100}:{p.four_hour_split % 100:02d}–15:30 IST, so one Daily = two 4H candles. "
            "Awaiting Piyush's confirmation.") if fh else ""
    ratios = [ratio_check(hc, mc, p), ratio_check(mc, lc, p)]
    return MtfResult(preset=preset, tiers=list(tiers), four_hour_note=note, ratios=ratios, higher=h, medium=m,
                     lower=lo, key_levels=key_levels(h, p.key_levels), zones=zs, setups=setups,
                     current=Current(higher_bias=hb, medium_trend=mt, lower_trend=lt, score=score, warning=warn,
                                     in_zone=live))
