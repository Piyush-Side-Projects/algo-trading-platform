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
* Value area (the rows holding 70% of the volume around the point of control, POC). Price advertises, volume
  confirms: the value area is the price the market accepted.
  - Where the buy sits: below the value area low = discount, at a thin row = a clean reaction or a fast exit, right on
    the POC = the busiest price, where price chops, so a poor place to buy.
  - Value migration: the value area of the last `migration_window` candles against the one before it. Higher and
    apart = buyers accepting higher prices; lower = sellers; overlapping = balance, where breakouts tend to fail.
  - The sweep: a wick below the value area low that closes back inside is a failed auction, a strong trap.
  - Acceptance: `accept_closes` closes in a row above the value area high (or below the low) = accepted there.
  - Where price is likely to slow on the way up (the first heavy band or the POC above the buy): a place for the partial.

These reads are soft: they add notes and tilt the target ranking, they never block a buy on their own.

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
    profile_lookback: int = Field(60, ge=20, le=1000, description="Candles in the volume profile used for the path to the target and the stop.")
    thin_path: float = Field(0.7, ge=0.1, le=1, description="Path to the target is a thin corridor when its rows average at most this share of the profile's average row.")
    path_weight: float = Field(0.5, ge=0, le=5, description="Final target ranking: bonus for a thin corridor, penalty for a heavy band in the way.")
    near_poc: float = Field(0.25, ge=0, le=3, description="A buy within this many average ranges of the POC is a buy in the chop.")
    migration_window: int = Field(20, ge=5, le=200, description="Candles in each value area compared for value migration (the last ones vs the ones before).")
    migration_overlap: float = Field(0.5, ge=0, le=1, description="Value areas overlapping by at least this share of the narrower one = balance, not migration.")
    accept_closes: int = Field(3, ge=1, le=10, description="Closes in a row outside the value area for price to count as accepted there.")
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
                        say=f"Heavy volume at ₹{b[0]:,.2f}–{b[1]:,.2f} on the way to the target: price tends to crawl there and may stall, a place to take part off.")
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


def migration(candles: list[Candle], at: int, vp: VolumeParams, p: BookParams) -> str | None:
    """"up" | "down" | "balance": the value area of the last `migration_window` candles vs the window before it."""
    w = p.migration_window
    if at + 1 < 2 * w:
        return None
    now = volume_profile(candles, vp, at - w + 1, at)
    before = volume_profile(candles, vp, at - 2 * w + 1, at - w)
    if None in (now.vah, now.val, before.vah, before.val):
        return None
    overlap = min(now.vah, before.vah) - max(now.val, before.val)
    narrow = min(now.vah - now.val, before.vah - before.val) or 1e-9
    if overlap / narrow >= p.migration_overlap:
        return "balance"
    return "up" if (now.vah + now.val) > (before.vah + before.val) else "down"


def acceptance(candles: list[Candle], prof: VolumeProfile, p: BookParams) -> str:
    """"above" / "below" when the last `accept_closes` closes all sit outside the value area, else "inside"."""
    if prof.vah is None or prof.val is None or len(candles) < p.accept_closes:
        return "inside"
    last = [c.close for c in candles[-p.accept_closes:]]
    if all(x > prof.vah for x in last):
        return "above"
    if all(x < prof.val for x in last):
        return "below"
    return "inside"


class BookNote(BaseModel):
    key: str  # "entry" | "migration" | "sweep" | "partial" | "path" | "stop"
    tone: str  # "good" | "bad" | "neutral"
    text: str


class BookRead(BaseModel):
    """Volume-profile read of the call: where the buy sits in value, value migration, the sweep, the way to the target
    and the area around the stop."""
    poc: float | None = None
    vah: float | None = None
    val: float | None = None
    window: int = 0  # candles in the profile
    entry: str | None = None  # "lvn" | "poc" | "discount" | "premium" | "value" (where the buy sits)
    entry_in_lvn: bool = False
    entry_near_poc: bool = False
    migration: str | None = None  # "up" | "down" | "balance"
    acceptance: str = "inside"  # "above" | "below" | "inside" (last closes vs the value area)
    failed_auction: bool = False  # the setup's sweep wicked below the value area low and closed back inside
    partial_at: float | None = None  # first heavy band / POC above the buy and short of the target
    tag: str | None = None  # the one-word verdict for the panel row
    tone: str = "neutral"  # its tone
    path: PathRead | None = None
    stop: StopRead | None = None
    notes: list[BookNote] = []


def _entry(prof: VolumeProfile, buy: float, ar: float, p: BookParams) -> tuple[str, bool, bool]:
    row = next((r for r in prof.rows if r.low <= buy <= r.high), None)
    in_lvn = row is not None and row.node == "lvn"
    near = prof.poc is not None and abs(buy - prof.poc) <= p.near_poc * ar
    if near:
        return "poc", in_lvn, True
    if in_lvn:
        return "lvn", True, False
    if prof.val is not None and buy <= prof.val:
        return "discount", False, False
    if prof.vah is not None and buy >= prof.vah:
        return "premium", False, False
    return "value", False, False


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
    last = len(candles) - 1
    prof = profile_at(candles, last, vp, p)
    ar = avg_range(candles, last, p.lookback) or 0.0
    out = BookRead(poc=prof.poc, vah=prof.vah, val=prof.val, window=prof.end_index - prof.start_index + 1,
                   path=path_read(prof, buy, target, p), stop=stop_read(prof, setup.stop, buy),
                   migration=migration(candles, last, vp, p), acceptance=acceptance(candles, prof, p))
    out.entry, out.entry_in_lvn, out.entry_near_poc = _entry(prof, buy, ar, p)
    note = out.notes.append
    # Where the buy sits.
    if out.entry == "poc":
        note(BookNote(key="entry", tone="bad", text=f"Buy at ₹{buy:,.2f} is right on the busiest price (POC ₹{prof.poc:,.2f}): price tends to chop there."))
    elif out.entry == "lvn":
        note(BookNote(key="entry", tone="good", text=f"Buy at ₹{buy:,.2f} sits in a thin volume row: price tends to react sharply there."))
    elif out.entry == "discount":
        note(BookNote(key="entry", tone="good", text=f"Buy at ₹{buy:,.2f} is below the value area low ₹{prof.val:,.2f}: a discount to accepted value."))
    elif out.entry == "premium":
        note(BookNote(key="entry", tone="bad", text=f"Buy at ₹{buy:,.2f} is above the value area high ₹{prof.vah:,.2f}: paying a premium to accepted value."))
    # Value migration.
    if out.migration == "up":
        note(BookNote(key="migration", tone="good", text=f"Value is moving up: the last {p.migration_window} candles traded most of their volume higher than the {p.migration_window} before."))
    elif out.migration == "down":
        note(BookNote(key="migration", tone="bad", text=f"Value is moving down: the last {p.migration_window} candles traded most of their volume lower than the {p.migration_window} before."))
    elif out.migration == "balance":
        note(BookNote(key="migration", tone="neutral", text="Value areas overlap: the stock is in balance, breakouts tend to fail."))
    # The sweep: a failed auction below value.
    k = getattr(setup, "sweep_index", None)
    if k is not None and 0 < k <= last:
        before = profile_at(candles, k - 1, vp, p)
        c = candles[k]
        if before.val is not None and c.low < before.val < c.close:
            out.failed_auction = True
            note(BookNote(key="sweep", tone="good", text=f"The sweep wicked below the value area low ₹{before.val:,.2f} and closed back inside: a failed auction, sellers ran out."))
    # Where price is likely to slow on the way up: a place for the partial.
    stops = [b[0] for b in _bands([r for r in prof.rows if r.low > buy and r.low < target])]
    if prof.poc is not None and buy + p.near_poc * ar < prof.poc < target:
        stops.append(prof.poc)
    if stops:
        out.partial_at = round(min(stops), 2)
        same = out.path is not None and out.path.band is not None and abs(out.path.band[0] - out.partial_at) < 1e-6
        if not same and (setup.t1 is None or out.partial_at < setup.t1):
            note(BookNote(key="partial", tone="neutral", text=f"Heavy volume from ₹{out.partial_at:,.2f}: price tends to slow there, a place to take part off."))
    if out.path is not None and out.path.kind != "normal":
        note(BookNote(key="path", tone="good" if out.path.kind == "thin" else "bad", text=out.path.say))
    if out.stop is not None and out.stop.kind != "normal":
        note(BookNote(key="stop", tone="good" if out.stop.kind == "cushioned" else "bad", text=out.stop.say))
    # One verdict for the panel row: the entry read wins, then migration.
    if out.entry_near_poc:
        out.tag, out.tone = "Near POC, chop", "bad"
    elif out.entry_in_lvn:
        out.tag, out.tone = "Thin-volume entry", "good"
    elif out.entry == "discount":
        out.tag, out.tone = "Below value", "good"
    elif out.entry == "premium":
        out.tag, out.tone = "Above value", "bad"
    elif out.migration == "balance":
        out.tag, out.tone = "Balance", "neutral"
    else:
        out.tag, out.tone = "Inside value", "neutral"
    return out
