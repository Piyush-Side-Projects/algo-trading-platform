"""Trading sessions, adapted to the NSE cash market.

The source material is about forex's Asian / London / New York sessions. NSE equities trade one session a day,
9:15 to 15:30 IST, so the same ideas are mapped onto parts of that day:

* Segments: opening (news and whipsaw, wait for the first reaction to settle), morning (the day's
  direction usually forms), midday lull (thin, ranging), afternoon (Europe opens around 13:30 IST)
  and closing hour. Each says whether it suits breakouts and range-sweep entries.
* Ranges whose stops get swept (the analog of the Asian range): the opening range (first 15 minutes
  by default) and the previous day's high and low.
* Range sweep setup (the analog of the London-open Asian range sweep): after the range forms, price
  trades beyond its high or low, then a candle closes back inside = entry, stop just beyond the sweep
  extreme, target the opposite boundary (or the next external swing beyond it), with the risk:reward.

All times are bar start times in IST. Daily and higher charts have no sessions. Setups are analysis
only: nothing here places an order, and the outcome is a hypothetical read of the candles that follow.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from pydantic import BaseModel, Field

from app.analysis.structure import Swing
from app.analysis.volume import volume_ratio
from app.core.models import Candle

IST = timezone(timedelta(hours=5, minutes=30))
MARKET_OPEN, MARKET_CLOSE = 915, 1530  # NSE cash session, HHMM IST


def _hhmm(default: int, what: str):
    return Field(default, ge=915, le=1530, description=f"{what} (24h HHMM, IST).")


class SessionParams(BaseModel):
    opening_end: int = _hhmm(1015, "End of the opening segment (news and whipsaw)")
    lull_start: int = _hhmm(1130, "Start of the midday lull")
    lull_end: int = _hhmm(1330, "End of the midday lull")
    closing_start: int = _hhmm(1430, "Start of the closing hour")
    opening_range_minutes: int = Field(15, ge=5, le=120, description=(
        "Minutes from 9:15 that build the opening range (the analog of the Asian range)."))
    use_prev_day: int = Field(1, ge=0, le=1, description="1 = also look for sweeps of the previous day's high and low.")
    setup_until: int = _hhmm(1130, "Last time a range sweep can start a setup")
    recovery_candles: int = Field(3, ge=1, le=20, description=(
        "Candles (counting the first one beyond the range) for a close back inside the range."))
    stop_buffer_pct: float = Field(0.05, ge=0, le=2, description="Stop this % beyond the sweep extreme.")
    min_rr: float = Field(2.0, ge=0.5, le=10, description="Risk:reward at or above this is flagged as meeting the bar (typical: 1:2).")


SEGMENTS = ["opening", "morning", "lull", "afternoon", "closing"]
SEGMENT_INFO = {
    "opening": ("Opening", "News reaction and whipsaws; the opening range forms. Let the first reaction settle.", False, True),
    "morning": ("Morning", "The day's direction usually forms; follow-through and range sweeps are most reliable.", True, True),
    "lull": ("Midday lull", "Volume dries up and price ranges; don't expect sustained breakouts.", False, False),
    "afternoon": ("Afternoon", "Activity picks up as Europe opens (about 13:30 IST).", True, False),
    "closing": ("Closing hour", "Volume returns into the close as positions are squared off; trend days can extend.", True, False),
}  # label, character, suits breakouts, suits range-sweep entries


class Segment(BaseModel):
    key: str
    label: str
    start: int  # HHMM
    end: int
    character: str
    breakouts: bool
    range_sweeps: bool


class DayRange(BaseModel):
    kind: str  # "opening_range" | "prev_day"
    day: date
    high: float
    low: float
    start_index: int  # first candle of the day the range applies to (prev_day) or that builds it (opening range)
    known_index: int  # first candle that can trade against the finished range
    end_index: int  # last candle of the day


class SweepSetup(BaseModel):
    day: date
    range_kind: str  # "opening_range" | "prev_day"
    side: str  # "high" (swept above, short setup) | "low" (swept below, long setup)
    direction: str  # "bearish" | "bullish"
    range_high: float
    range_low: float
    sweep_index: int  # first candle beyond the range
    sweep_ts: datetime
    extreme: float
    entry_index: int  # recovery candle that closed back inside
    entry_ts: datetime
    entry: float
    stop: float
    target: float  # opposite boundary of the range
    rr: float
    next_target: float | None = None  # next external swing beyond the opposite boundary, if any
    next_rr: float | None = None
    meets_rr: bool
    segment: str  # segment of the entry candle
    sweep_volume_ratio: float
    outcome: str = "open"  # "target" | "stopped" | "end_of_day" | "open" (hypothetical, from later candles)
    outcome_index: int | None = None
    result_r: float | None = None
    note: str = ""


class SessionResult(BaseModel):
    available: bool
    note: str = ""
    segments: list[Segment] = []
    candle_segments: list[str | None] = []
    ranges: list[DayRange] = []
    setups: list[SweepSetup] = []
    current: Segment | None = None  # segment of the last candle


def _mins(hhmm: int) -> int:
    return hhmm // 100 * 60 + hhmm % 100


def segments(p: SessionParams) -> list[Segment]:
    bounds = [MARKET_OPEN, p.opening_end, p.lull_start, p.lull_end, p.closing_start, MARKET_CLOSE]
    out = []
    for k, key in enumerate(SEGMENTS):
        label, char, brk, swp = SEGMENT_INFO[key]
        out.append(Segment(key=key, label=label, start=bounds[k], end=bounds[k + 1], character=char,
                           breakouts=brk, range_sweeps=swp))
    return out


def segment_of(ts: datetime, segs: list[Segment]) -> str | None:
    t = ts.astimezone(IST)
    hhmm = t.hour * 100 + t.minute
    for s in segs:
        if s.start <= hhmm < s.end:
            return s.key
    return None


def _days(candles: list[Candle]) -> list[tuple[date, int, int]]:
    out: list[tuple[date, int, int]] = []
    for i, c in enumerate(candles):
        d = c.ts.astimezone(IST).date()
        if out and out[-1][0] == d:
            out[-1] = (d, out[-1][1], i)
        else:
            out.append((d, i, i))
    return out


def day_ranges(candles: list[Candle], interval_minutes: int, p: SessionParams) -> list[DayRange]:
    out: list[DayRange] = []
    days = _days(candles)
    or_end = _mins(MARKET_OPEN) + p.opening_range_minutes
    for n, (d, a, b) in enumerate(days):
        if p.use_prev_day and n > 0:
            _, pa, pb = days[n - 1]
            prev = candles[pa:pb + 1]
            out.append(DayRange(kind="prev_day", day=d, high=max(c.high for c in prev), low=min(c.low for c in prev),
                                start_index=a, known_index=a, end_index=b))
        if interval_minutes > p.opening_range_minutes:
            continue  # bars too coarse to isolate the opening range
        built = [i for i in range(a, b + 1) if _mins(_hm(candles[i])) + interval_minutes <= or_end]
        if not built or built[-1] >= b:
            continue
        out.append(DayRange(kind="opening_range", day=d, high=max(candles[i].high for i in built),
                            low=min(candles[i].low for i in built), start_index=built[0], known_index=built[-1] + 1,
                            end_index=b))
    return out


def _hm(c: Candle) -> int:
    t = c.ts.astimezone(IST)
    return t.hour * 100 + t.minute


def _next_swing(swings: list[Swing], kind: str, beyond: float, bullish: bool, known_at: int) -> float | None:
    """Nearest confirmed external swing past the opposite range boundary (above for longs, below for shorts)."""
    lv = [s.price for s in swings if s.kind == kind and s.confirmed_index <= known_at
          and (s.price > beyond if bullish else s.price < beyond)]
    return (min(lv) if bullish else max(lv)) if lv else None


def find_setups(candles: list[Candle], ranges: list[DayRange], segs: list[Segment], swings: list[Swing],
                p: SessionParams, vol_lookback: int = 20) -> list[SweepSetup]:
    out: list[SweepSetup] = []
    last_start = _mins(p.setup_until)
    for r in ranges:
        for side in ("high", "low"):
            up = side == "high"  # swept above the range high -> short setup
            i = r.known_index
            while i <= r.end_index and _mins(_hm(candles[i])) < last_start:
                c = candles[i]
                beyond = c.high > r.high if up else c.low < r.low
                if not beyond:
                    i += 1
                    continue
                # first candle beyond the range: look for a close back inside within the recovery window
                extreme, entry_i = c.high if up else c.low, None
                for j in range(i, min(i + p.recovery_candles, r.end_index + 1)):
                    k = candles[j]
                    extreme = max(extreme, k.high) if up else min(extreme, k.low)
                    if (k.close < r.high) if up else (k.close > r.low):
                        entry_i = j
                        break
                if entry_i is None:
                    break  # accepted beyond the range: a breakout, not a sweep
                out.append(_setup(candles, r, side, i, entry_i, extreme, segs, swings, p, vol_lookback))
                break
    out.sort(key=lambda s: s.entry_index)
    return out


def _setup(candles: list[Candle], r: DayRange, side: str, i: int, e: int, extreme: float, segs: list[Segment],
           swings: list[Swing], p: SessionParams, vol_lookback: int) -> SweepSetup:
    up = side == "high"
    entry = candles[e].close
    buf = extreme * p.stop_buffer_pct / 100
    stop = extreme + buf if up else extreme - buf
    target = r.low if up else r.high
    risk = abs(stop - entry)
    rr = abs(entry - target) / risk if risk > 0 else 0.0
    nxt = _next_swing(swings, "low" if up else "high", target, not up, e)
    nrr = abs(entry - nxt) / risk if nxt is not None and risk > 0 else None
    seg = segment_of(candles[e].ts, segs) or "opening"
    name = "opening range" if r.kind == "opening_range" else "previous day"
    s = SweepSetup(day=r.day, range_kind=r.kind, side=side, direction="bearish" if up else "bullish",
                   range_high=r.high, range_low=r.low, sweep_index=i, sweep_ts=candles[i].ts, extreme=extreme,
                   entry_index=e, entry_ts=candles[e].ts, entry=entry, stop=round(stop, 2), target=target,
                   rr=round(rr, 2), next_target=nxt, next_rr=round(nrr, 2) if nrr is not None else None,
                   meets_rr=rr >= p.min_rr or (nrr is not None and nrr >= p.min_rr), segment=seg,
                   sweep_volume_ratio=round(volume_ratio(candles, i, vol_lookback), 2))
    # Hypothetical outcome from the candles after entry, same day. A candle touching both = stopped (conservative).
    for j in range(e + 1, r.end_index + 1):
        k = candles[j]
        hit_stop = k.high >= stop if up else k.low <= stop
        hit_target = k.low <= target if up else k.high >= target
        if hit_stop or hit_target:
            s.outcome, s.outcome_index = ("stopped", j) if hit_stop else ("target", j)
            s.result_r = -1.0 if hit_stop else s.rr
            break
    else:
        if r.end_index < len(candles) - 1 or _hm(candles[r.end_index]) >= 1515:
            s.outcome, s.outcome_index = "end_of_day", r.end_index
            s.result_r = round((entry - candles[r.end_index].close if up else candles[r.end_index].close - entry) / risk, 2) if risk else 0.0
    s.note = (f"Swept the {name} {'high' if up else 'low'} {r.high if up else r.low:,.2f}, closed back inside: "
              f"{'short' if up else 'long'} at {entry:,.2f}, stop {s.stop:,.2f}, target {target:,.2f} (1:{s.rr:.1f}).")
    if not SEGMENT_INFO[seg][3]:
        s.note += f" Entry in the {SEGMENT_INFO[seg][0].lower()}, which doesn't suit this setup."
    return s


def analyze_sessions(candles: list[Candle], interval_minutes: int, swings: list[Swing],
                     p: SessionParams | None = None, vol_lookback: int = 20) -> SessionResult:
    p = p or SessionParams()
    if interval_minutes >= 24 * 60 or not candles:
        return SessionResult(available=False, note="Sessions apply to intraday charts only (5m, 15m, 1h).")
    if not (MARKET_OPEN <= p.opening_end <= p.lull_start <= p.lull_end <= p.closing_start <= MARKET_CLOSE):
        return SessionResult(available=False, note="Session times must be in order: opening end ≤ lull start ≤ lull end ≤ closing start.")
    segs = segments(p)
    ranges = day_ranges(candles, interval_minutes, p)
    note = "" if interval_minutes <= p.opening_range_minutes else (
        f"Bars of {interval_minutes} min are too coarse for a {p.opening_range_minutes}-minute opening range; "
        "only previous-day ranges are used. Use 5m or 15m.")
    cs = [segment_of(c.ts, segs) for c in candles]
    cur = next((s for s in segs if s.key == cs[-1]), None)
    return SessionResult(available=True, note=note, segments=segs, candle_segments=cs, ranges=ranges,
                         setups=find_setups(candles, ranges, segs, swings, p, vol_lookback), current=cur)
