"""Candles and volume in place of the order book.

The app has no market-depth feed (the live order book needs a paid depth subscription), so the walls and empty
stretches of the book are read from what they leave on the chart:

* Level fatigue. Support is a wall of resting buy orders and resistance a wall of resting sell orders. Every test
  uses up part of the wall: the first visit bounces hard, the second less, the third barely, and by the fourth the
  orders are gone and price goes through. A test is price coming back within `tolerance` average ranges of the level
  after having moved at least `separation` average ranges away, without closing through it. The bounce after each
  test is measured too, so a shrinking bounce shows the wall thinning.
  - A resistance target tested again and again is more likely to give way: it ranks higher as the final target.
  - A demand zone already tested `exhausted_tests` times is not bought on the next visit.
* Volume profile (volume per price row, from OHLCV, see `volume.volume_profile`) over the last `profile_lookback`
  candles. Heavy rows are prices where a lot traded before: price crawls there. Thin rows are prices where little
  traded: price moves fast through them.
  - A target behind a thin corridor is easier to reach; a heavy band on the way can stall the move.
  - A stop in a thin row with no heavy band between it and the buy is easier to run.

Every threshold is a setting with a default.
"""
from __future__ import annotations

from pydantic import BaseModel, Field

from app.analysis.structure import avg_range
from app.analysis.volume import VolumeParams, VolumeProfile, volume_profile
from app.core.models import Candle


class BookParams(BaseModel):
    tolerance: float = Field(0.25, ge=0, le=3, description="A candle tests a level when it trades within this many average ranges of it.")
    separation: float = Field(1.0, ge=0.1, le=20, description="Between two tests price must close at least this many average ranges away from the level.")
    worn_tests: int = Field(2, ge=1, le=10, description="Tests already held for a level to count as worn (a weaker bounce is expected).")
    exhausted_tests: int = Field(3, ge=1, le=10, description="Tests already held for a level to count as used up: the next visit is likely to break it.")
    hold_exhausted: bool = Field(True, description="Hold a buy on a demand zone that has already held this many tests (unless this visit is defended).")
    fatigue_weight: float = Field(1.0, ge=0, le=5, description="Final target ranking: bonus for a used-up resistance (half of it for a worn one).")
    profile_lookback: int = Field(120, ge=20, le=1000, description="Candles in the volume profile used for the path to the target and the stop.")
    thin_path: float = Field(0.7, ge=0.1, le=1, description="Path to the target is a thin corridor when its rows average at most this share of the profile's average row.")
    path_weight: float = Field(0.5, ge=0, le=5, description="Final target ranking: bonus for a thin corridor, penalty for a heavy band in the way.")
    lookback: int = Field(20, ge=5, le=100, description="Candles for the average candle range.")


class LevelTests(BaseModel):
    tests: list[int] = []  # candle index of each test that held
    bounces: list[float] = []  # move away after each test, in average ranges
    broke: int | None = None  # the close through the level, if any


def count_tests(candles: list[Candle], top: float, bottom: float, side: str, start: int, end: int, p: BookParams) -> LevelTests:
    """Tests of a level (or zone) as `side` ("support" below price, "resistance" above) over candles[start..end]."""
    out = LevelTests()
    end = min(end, len(candles) - 1)
    if start > end or start < 0:
        return out
    ar = avg_range(candles, end, p.lookback) or 0.0
    if ar <= 0:
        return out
    tol, sep = p.tolerance * ar, p.separation * ar
    sup = side == "support"
    armed = False
    peak = 0.0
    for i in range(start, end + 1):
        c = candles[i]
        if (c.close < bottom) if sup else (c.close > top):
            out.broke = i
            break
        touch = (c.low <= top + tol) if sup else (c.high >= bottom - tol)
        if armed and touch:
            if out.tests:
                out.bounces.append(round(peak / ar, 1))
            out.tests.append(i)
            armed, peak = False, 0.0
            continue
        if out.tests:
            peak = max(peak, (c.high - top) if sup else (bottom - c.low))
        if not armed and ((c.close > top + sep) if sup else (c.close < bottom - sep)):
            armed = True
    if out.tests:
        out.bounces.append(round(peak / ar, 1))
    return out


def fatigue(held: int, p: BookParams) -> str:
    """fresh (never tested) | tested (once) | worn | exhausted, from the tests a level has already held."""
    if held >= p.exhausted_tests:
        return "exhausted"
    if held >= p.worn_tests:
        return "worn"
    return "tested" if held >= 1 else "fresh"


_ORD = {1: "First", 2: "Second", 3: "Third", 4: "Fourth", 5: "Fifth"}


def support_words(held: int, bounces: list[float], p: BookParams) -> tuple[str, str]:
    """(plain line, tone) for the next / current visit to a demand zone that has held `held` tests before."""
    visit = _ORD.get(held + 1, f"Visit {held + 1}:").rstrip(":")
    f = fatigue(held, p)
    trail = ""
    if len(bounces) >= 2:
        trail = " Bounces so far " + " → ".join(f"{b:g}" for b in bounces) + " average ranges."
    if f == "fresh":
        return f"{visit} visit: the buyers' wall is untouched.", "good"
    if f == "tested":
        return f"{visit} visit: the last bounce used up part of the buyers, expect a smaller one.{trail}", "neutral"
    if f == "worn":
        return f"{visit} visit after {held} tests: the wall is thin, it may barely bounce.{trail}", "bad"
    return f"{visit} visit after {held} tests: the buyers are likely used up, a break is likely.{trail}", "bad"


# --- Volume profile reads -------------------------------------------------------------------------------------------

class PathRead(BaseModel):
    kind: str  # "thin" | "heavy" | "normal"
    ratio: float  # path rows' average volume / the profile's average row
    band: list[float] | None = None  # the heavy band in the way [low, high]
    say: str


class StopRead(BaseModel):
    kind: str  # "thin" | "cushioned" | "normal"
    band: list[float] | None = None  # the heavy band between the stop and the buy [low, high]
    say: str


def profile_at(candles: list[Candle], at: int, vp: VolumeParams, p: BookParams) -> VolumeProfile:
    """Volume profile of the `profile_lookback` candles up to and including `at` (nothing later)."""
    return volume_profile(candles, vp, max(0, at - p.profile_lookback + 1), at)


def _bands(rows) -> list[list[float]]:
    """Contiguous heavy rows merged into bands."""
    out: list[list[float]] = []
    for r in rows:
        if r.node != "hvn":
            continue
        if out and abs(out[-1][1] - r.low) < 1e-9:
            out[-1][1] = r.high
        else:
            out.append([r.low, r.high])
    return [[round(a, 2), round(b, 2)] for a, b in out]


def path_read(prof: VolumeProfile, start: float, target: float, p: BookParams) -> PathRead | None:
    """Is the way from `start` to `target` a thin corridor (fast) or does a heavy band sit in it (slow)?"""
    rows = prof.rows
    if not rows or start == target:
        return None
    mean = sum(r.volume for r in rows) / len(rows)
    if mean <= 0:
        return None
    lo, hi = sorted((start, target))
    up = target > start
    # Rows overlapping the path, weighted by the overlap; prices outside the profile traded nothing in the window.
    vol = covered = 0.0
    for r in rows:
        ov = min(hi, r.high) - max(lo, r.low)
        if ov > 0 and r.high > r.low:
            vol += r.volume * ov / (r.high - r.low)
            covered += ov
    span = hi - lo
    step = (rows[0].high - rows[0].low) or span
    ratio = round((vol / (span / step)) / mean, 2) if span > 0 else 1.0
    # A heavy band counts as "in the way" only past the start's own row (the buy zone itself is often heavy).
    ahead = [r for r in rows if (r.low > start if up else r.high < start) and (r.low < target if up else r.high > target)]
    bands = _bands(ahead if up else sorted(ahead, key=lambda r: r.low))
    if bands:
        b = bands[0] if up else bands[-1]
        return PathRead(kind="heavy", ratio=ratio, band=b,
                        say=f"Heavy volume at ₹{b[0]:,.2f}–{b[1]:,.2f} on the way to the target: price tends to crawl there and may stall.")
    if ratio <= p.thin_path:
        return PathRead(kind="thin", ratio=ratio,
                        say="Thin volume on the way to the target: little traded there before, price tends to move fast.")
    return PathRead(kind="normal", ratio=ratio, say="Ordinary volume on the way to the target.")


def stop_read(prof: VolumeProfile, stop: float, buy: float) -> StopRead | None:
    """Is there a heavy band between the stop and the buy (a cushion), or does the stop sit in a thin row?"""
    rows = prof.rows
    if not rows or buy <= stop:
        return None
    shelf = _bands([r for r in rows if r.high > stop and r.low < buy])
    if shelf:
        b = max(shelf, key=lambda x: x[1])
        return StopRead(kind="cushioned", band=b,
                        say=f"Heavy volume at ₹{b[0]:,.2f}–{b[1]:,.2f} between the stop and the buy: a cushion of past buying under the trade.")
    row = next((r for r in rows if r.low <= stop <= r.high), None)
    if row is None or row.node == "lvn":
        return StopRead(kind="thin", say="Stop sits in a thin volume zone with nothing heavy above it: one fast push can run it.")
    return StopRead(kind="normal", say="Ordinary volume around the stop.")


class BookNote(BaseModel):
    key: str  # "path" | "stop"
    tone: str  # "good" | "bad" | "neutral"
    text: str


class BookRead(BaseModel):
    """Volume-profile read of the call: the way to the target and the area around the stop."""
    path: PathRead | None = None
    stop: StopRead | None = None
    notes: list[BookNote] = []


def read_book(candles: list[Candle], setup, vp: VolumeParams | None = None, p: BookParams | None = None) -> BookRead | None:
    """For the current long setup: the path from the buy to the final target and the stop's surroundings, read from
    the volume profile of the last `profile_lookback` candles."""
    vp, p = vp or VolumeParams(), p or BookParams()
    if setup is None or setup.direction != "bullish" or setup.stop is None or not candles:
        return None
    buy = setup.entry if setup.entry is not None else setup.limit_entry
    target = setup.final if setup.final is not None else setup.t1
    if buy is None or target is None or buy <= setup.stop:
        return None
    prof = profile_at(candles, len(candles) - 1, vp, p)
    out = BookRead(path=path_read(prof, buy, target, p), stop=stop_read(prof, setup.stop, buy))
    if out.path is not None and out.path.kind != "normal":
        out.notes.append(BookNote(key="path", tone="good" if out.path.kind == "thin" else "bad", text=out.path.say))
    if out.stop is not None and out.stop.kind != "normal":
        out.notes.append(BookNote(key="stop", tone="good" if out.stop.kind == "cushioned" else "bad", text=out.stop.say))
    return out
