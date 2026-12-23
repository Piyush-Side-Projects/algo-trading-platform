"""Volume analysis.

Volume measures participation (conviction), never direction or who traded. So nothing here creates
a signal on its own: every read either confirms or questions something the structure already shows.

* Per-candle read: price up/down (close vs previous close) x volume up/down (vs the recent average),
  mapped to the four combinations and read against the current structure trend.
* Key-candle tags: BOS/CHoCH break candles, sweep candles and FVG displacement candles.
* Volume profile: volume per price level, approximated from OHLCV by spreading each candle's volume
  evenly across its high-low range (no tick or depth data), with high- and low-volume nodes.
* Summary: the 3-step check (key-candle volume, vs average, aligned or diverging with structure).
"""
from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from pydantic import BaseModel, Field

from app.core.models import Candle

if TYPE_CHECKING:  # imported only for type hints, to avoid import cycles
    from app.analysis.fvg import Fvg
    from app.analysis.liquidity import Sweep
    from app.analysis.structure import StructureEvent


class VolumeParams(BaseModel):
    lookback: int = Field(20, ge=2, le=200, description="Candles before each candle used for the average volume.")
    high_ratio: float = Field(1.2, ge=1, le=10, description=(
        "Volume up (expanding): candle volume is at least this multiple of the recent average."))
    low_ratio: float = Field(0.8, ge=0, le=1, description=(
        "Volume down (declining): candle volume is at most this multiple of the average. In between = no read."))
    sweep_ratio: float = Field(1.5, ge=1, le=10, description=(
        "A sweep counts as 'very high volume' (liquidity absorbed) at this multiple of the average."))
    profile_bins: int = Field(24, ge=5, le=200, description="Price rows in the volume profile.")
    hvn_ratio: float = Field(1.5, ge=1, le=10, description=(
        "High-volume node: a profile row with at least this multiple of the average row volume."))
    lvn_ratio: float = Field(0.5, ge=0, le=1, description=(
        "Low-volume node: a profile row with at most this multiple of the average row volume."))
    value_area_pct: float = Field(70, ge=50, le=95, description="Value area: share of the profile's volume around the POC.")


COMBO_TEXT = {
    "up_up": "Price up + volume up: most bullish, broadening buying conviction.",
    "up_down": "Price up + volume down: fewer participants behind the push.",
    "down_up": "Price down + volume up: most bearish, expanding selling conviction.",
    "down_down": "Price down + volume down: selling lacks conviction.",
}


class CandleVolume(BaseModel):
    index: int
    ratio: float  # volume / average of the previous `lookback` candles
    level: str  # "high" | "average" | "low"
    price: str  # "up" | "down" | "flat"
    combo: str | None = None  # "up_up" | "up_down" | "down_up" | "down_down" (None when there is no read)
    signal: str | None = None  # "continuation" | "exhaustion_warning" | "healthy_pullback" | "counter_trend_conviction"
    alignment: str | None = None  # "aligned" | "diverging" (with the structure trend)
    note: str = ""


class VolumeTag(BaseModel):
    """Volume read on one key candle. verdict never adds a signal, it only confirms or questions one."""
    index: int
    ratio: float
    level: str  # "high" | "average" | "low"
    verdict: str  # "confirms" | "questions" | "neutral"
    note: str


class ProfileRow(BaseModel):
    low: float
    high: float
    volume: float
    node: str  # "hvn" | "lvn" | "normal"


class VolumeProfile(BaseModel):
    start_index: int
    end_index: int
    rows: list[ProfileRow]
    poc: float | None = None  # middle of the busiest row (point of control)
    vah: float | None = None  # value area high: top of the rows holding `value_area_pct` of the volume around the POC
    val: float | None = None  # value area low


class KeyCandle(BaseModel):
    index: int
    ts: datetime
    kind: str  # "BOS" | "CHoCH" | "sweep" | "FVG"
    direction: str
    tag: VolumeTag


class VolumeSummary(BaseModel):
    """The 3-step confirmation framework for the most recent key candle."""
    trend: str
    key: KeyCandle | None = None
    steps: list[str] = []
    overall: str  # "aligned" | "diverging" | "mixed" | "neutral" | "no_key_candle"
    recent_warnings: int = 0  # exhaustion warnings in the last `lookback` candles


class VolumeResult(BaseModel):
    candles: list[CandleVolume]
    profile: VolumeProfile
    key_candles: list[KeyCandle]
    summary: VolumeSummary


def average_volume(candles: list[Candle], t: int, lookback: int) -> float:
    w = [c.volume for c in candles[max(0, t - lookback):t]]
    return sum(w) / len(w) if w else 0.0


def volume_ratio(candles: list[Candle], t: int, lookback: int) -> float:
    avg = average_volume(candles, t, lookback)
    return candles[t].volume / avg if avg > 0 else 0.0


def _level(r: float, p: VolumeParams) -> str:
    return "high" if r >= p.high_ratio else "low" if r <= p.low_ratio else "average"


def classify_candles(candles: list[Candle], trend_by_bar: list[str], p: VolumeParams) -> list[CandleVolume]:
    """The four combinations, read against the structure trend on each candle.

    The table is written for an uptrend: up+low volume warns of exhaustion and down+low volume
    is a healthy pullback. In a bearish trend the same logic is mirrored; when ranging there is only a
    conviction read (no pullback or exhaustion label), because there is no trend to pull back in.
    """
    out = []
    for i, c in enumerate(candles):
        if i == 0:
            out.append(CandleVolume(index=0, ratio=0.0, level="average", price="flat", note="No prior candles."))
            continue
        r = volume_ratio(candles, i, p.lookback)
        lvl = _level(r, p)
        prev = candles[i - 1].close
        price = "up" if c.close > prev else "down" if c.close < prev else "flat"
        cv = CandleVolume(index=i, ratio=round(r, 2), level=lvl, price=price)
        if price == "flat" or lvl == "average":
            cv.note = f"Volume {r:.1f}x average: no read." if price != "flat" else "Close unchanged: no read."
            out.append(cv)
            continue
        cv.combo = f"{price}_{'up' if lvl == 'high' else 'down'}"
        trend = trend_by_bar[i] if i < len(trend_by_bar) else "ranging"
        with_trend = (trend == "bullish" and price == "up") or (trend == "bearish" and price == "down")
        if trend == "ranging":
            cv.signal = None
        elif lvl == "high":
            cv.signal = "continuation" if with_trend else "counter_trend_conviction"
            cv.alignment = "aligned" if with_trend else "diverging"
        else:
            cv.signal = "exhaustion_warning" if with_trend else "healthy_pullback"
            cv.alignment = "diverging" if with_trend else "aligned"
        meaning = {
            "continuation": "supports the trend continuing.",
            "counter_trend_conviction": "real participation against the trend, caution.",
            "exhaustion_warning": "the trend push is thinning, often late before a stall.",
            "healthy_pullback": "a retracement rather than a reversal.",
            None: "no trend to read it against.",
        }[cv.signal]
        cv.note = f"{COMBO_TEXT[cv.combo]} Volume {r:.1f}x average, trend {trend}: {meaning}"
        out.append(cv)
    return out


def _tag(candles: list[Candle], t: int, p: VolumeParams, hi_note: str, lo_note: str) -> VolumeTag:
    r = volume_ratio(candles, t, p.lookback)
    lvl = _level(r, p)
    verdict = "confirms" if lvl == "high" else "questions" if lvl == "low" else "neutral"
    note = hi_note if lvl == "high" else lo_note if lvl == "low" else "Average volume: neither confirms nor questions it."
    return VolumeTag(index=t, ratio=round(r, 2), level=lvl, verdict=verdict, note=f"Volume {r:.1f}x average. {note}")


def tag_event(candles: list[Candle], ev: "StructureEvent", p: VolumeParams) -> VolumeTag:
    return _tag(candles, ev.index, p,
                f"Expanding volume on the {ev.kind}: broad agreement, stronger defence if retested.",
                f"Low volume on the {ev.kind}: thin participation, treat with caution.")


def tag_sweep(candles: list[Candle], s: "Sweep", p: VolumeParams) -> VolumeTag:
    r = volume_ratio(candles, s.index, p.lookback)
    lvl = _level(r, p)
    if s.status == "broke_through":
        verdict, note = "questions", "Price broke through after the sweep, so it was not absorbed."
    elif r >= p.sweep_ratio:
        held = " and it held" if s.status == "held" else ", recovery still pending"
        verdict, note = "confirms", f"Very high volume with a recovery{held}: liquidity absorbed by the other side."
    elif lvl == "low":
        verdict, note = "questions", "Low-volume sweep: far less convincing."
    else:
        verdict, note = "neutral", f"Volume below the {p.sweep_ratio:g}x 'very high' mark: not a convincing absorption."
    return VolumeTag(index=s.index, ratio=round(r, 2), level=lvl, verdict=verdict, note=f"Volume {r:.1f}x average. {note}")


def tag_fvg(candles: list[Candle], g: "Fvg", p: VolumeParams) -> VolumeTag:
    return _tag(candles, g.index, p,
                "High-volume displacement: stronger order imbalance behind the gap.",
                "Low-volume displacement: the gap carries less weight.")


def volume_profile(candles: list[Candle], p: VolumeParams, start: int = 0, end: int | None = None) -> VolumeProfile:
    """Volume per price row over candles[start..end], spreading each candle's volume over its range."""
    end = len(candles) - 1 if end is None else min(end, len(candles) - 1)
    sub = candles[start:end + 1]
    if not sub:
        return VolumeProfile(start_index=start, end_index=end, rows=[])
    lo, hi = min(c.low for c in sub), max(c.high for c in sub)
    n = p.profile_bins
    if hi <= lo:
        return VolumeProfile(start_index=start, end_index=end, poc=lo,
                             rows=[ProfileRow(low=lo, high=hi, volume=float(sum(c.volume for c in sub)), node="normal")])
    step = (hi - lo) / n
    vol = [0.0] * n
    for c in sub:
        if c.high <= c.low:
            vol[min(n - 1, int((c.low - lo) / step))] += c.volume
            continue
        a = max(0, int((c.low - lo) / step)); b = min(n - 1, int((c.high - lo) / step))
        span = c.high - c.low
        for k in range(a, b + 1):
            overlap = min(c.high, lo + (k + 1) * step) - max(c.low, lo + k * step)
            if overlap > 0:
                vol[k] += c.volume * overlap / span
    mean = sum(vol) / n
    rows = [ProfileRow(low=round(lo + k * step, 4), high=round(lo + (k + 1) * step, 4), volume=round(v, 2),
                       node="hvn" if mean and v >= p.hvn_ratio * mean else "lvn" if v <= p.lvn_ratio * mean else "normal")
            for k, v in enumerate(vol)]
    k = max(range(n), key=lambda i: vol[i])
    a, b = value_area(vol, k, p.value_area_pct)
    return VolumeProfile(start_index=start, end_index=end, rows=rows, poc=round(lo + (k + 0.5) * step, 4),
                         vah=round(lo + (b + 1) * step, 4), val=round(lo + a * step, 4))


def value_area(vol: list[float], poc: int, pct: float) -> tuple[int, int]:
    """Rows [a, b] holding `pct`% of the volume: start at the POC row and add the busier neighbour each step."""
    total = sum(vol)
    a = b = poc
    have = vol[poc]
    while total > 0 and have < total * pct / 100 and (a > 0 or b < len(vol) - 1):
        up = vol[b + 1] if b < len(vol) - 1 else -1.0
        down = vol[a - 1] if a > 0 else -1.0
        if up >= down:
            b += 1
            have += up
        else:
            a -= 1
            have += down
    return a, b


def summarize(key: KeyCandle | None, trend: str, recent: list[CandleVolume]) -> VolumeSummary:
    warnings = sum(1 for c in recent if c.signal == "exhaustion_warning")
    if key is None:
        return VolumeSummary(trend=trend, overall="no_key_candle", recent_warnings=warnings,
                             steps=["No BOS, CHoCH, sweep or FVG yet, so there is nothing for volume to confirm."])
    t = key.tag
    with_trend = trend == "ranging" or key.direction == trend
    step1 = f"Key candle: {key.kind} {key.direction} on volume {t.ratio:.1f}x the recent average."
    step2 = {"high": "Expanding volume: rising conviction.", "low": "Declining volume: fading conviction.",
             "average": "Average volume: no conviction read."}[t.level]
    if t.verdict == "confirms" and with_trend:
        overall, step3 = "aligned", "Structure and volume align: higher probability."
    elif t.verdict == "questions":
        overall, step3 = "diverging", "Volume questions the structure: exercise caution."
    elif t.verdict == "confirms":
        overall, step3 = "mixed", f"Volume backs a {key.direction} move against the {trend} trend: caution."
    else:
        overall, step3 = "neutral", "Volume neither confirms nor questions the structure."
    if warnings:
        step3 += f" {warnings} exhaustion warning(s) in the recent candles."
    return VolumeSummary(trend=trend, key=key, steps=[step1, step2, step3], overall=overall, recent_warnings=warnings)


def analyze_volume(candles: list[Candle], events: list["StructureEvent"], sweeps: list["Sweep"], fvgs: list["Fvg"],
                   trend_by_bar: list[str], trend: str, p: VolumeParams | None = None) -> VolumeResult:
    """Tags every key candle in place (ev.volume, s.volume, g.volume) and returns the volume read."""
    p = p or VolumeParams()
    keys: list[KeyCandle] = []
    for ev in events:
        ev.volume = tag_event(candles, ev, p)
        keys.append(KeyCandle(index=ev.index, ts=ev.ts, kind=ev.kind, direction=ev.direction, tag=ev.volume))
    for s in sweeps:
        s.volume = tag_sweep(candles, s, p)
        keys.append(KeyCandle(index=s.index, ts=s.ts, kind="sweep", direction=s.direction, tag=s.volume))
    for g in fvgs:
        g.volume = tag_fvg(candles, g, p)
        keys.append(KeyCandle(index=g.index, ts=g.ts, kind="FVG", direction=g.direction, tag=g.volume))
    keys.sort(key=lambda k: k.index)
    per = classify_candles(candles, trend_by_bar, p)
    return VolumeResult(candles=per, profile=volume_profile(candles, p), key_candles=keys,
                        summary=summarize(keys[-1] if keys else None, trend, per[-p.lookback:]))
