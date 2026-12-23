"""External vs internal range liquidity, ranked, for picking the final target.

External range liquidity sits at the edges of the range: previous day / week / month highs and lows, equal highs /
lows, intermediate and major swings. It is where price is going. Internal range liquidity sits inside the range:
minor swings and unfilled gaps (FVGs) left against the move. Price refuels there on the way.

Every untaken level beyond the trade is ranked on five reads:

1. Timeframe: month > week > day > major swing > intermediate swing > minor swing.
2. Obviousness: equal highs / lows (more touches = more stops), and levels where several reads stack.
3. Untouched: a level price already traded through is dropped (the orders are gone).
4. Age: older untouched levels hold more orders.
5. Path: the nearest clean external level in the bias direction gets a bonus.
6. Fatigue: a level tested again and again is a thinning wall, more likely to give way (see level_book).
7. Volume on the way: a thin corridor to the level is easier to cross, a heavy band in the way can stall the move.

The final target is the best ranked untaken external level no further than `max_target_r`. Internal levels (and
external ones skipped in between) are stepping stones: a partial or a stop move, never the full exit.
"""
from __future__ import annotations

from datetime import timedelta, timezone

from pydantic import BaseModel, Field

from app.analysis.level_book import BookParams, count_tests, fatigue, path_read, profile_at
from app.analysis.volume import VolumeParams
from app.core.models import Candle

IST = timezone(timedelta(hours=5, minutes=30))
_SIG = {"minor": 0, "intermediate": 1, "major": 2}
_PERIOD_RANK = {"day": 1, "week": 2, "month": 3}
_PERIOD_TAG = {"day": "D", "week": "W", "month": "M"}


class LiquidityRankParams(BaseModel):
    max_target_r: float = Field(8, ge=1, le=50, description="Final target: farthest external level considered, in R from the entry.")
    stepping_stones: int = Field(2, ge=0, le=5, description="Internal levels shown between T1 and the final target.")
    age_full: int = Field(40, ge=5, le=500, description="Candles untouched for the full age score.")
    trap_external: int = Field(1, ge=0, le=1, description="Stage 4: 1 = the sweep must take external liquidity (a minor internal sweep is inducement).")


class LiqLevel(BaseModel):
    """One liquidity level over its life: known from `start_index`, taken at `end_index` (None = still untaken)."""
    side: str  # "buy_side" (above highs) | "sell_side" (below lows)
    level: float
    scope: str  # "external" | "internal"
    tag: str  # short chart label: PWH, PDL, EQH×3, Swing high, FVG ...
    name: str  # plain words: "previous week high"
    tf_rank: int  # 0 minor .. 5 month
    touches: int = 1
    start_index: int
    end_index: int | None = None
    period: str | None = None  # "day" | "week" | "month" for period levels
    period_end: int | None = None  # last candle of that period


class RankedLevel(BaseModel):
    price: float
    side: str
    scope: str
    tag: str  # "PWH + EQH×2"
    why: str  # "previous week high, equal highs ×2, untouched 34 candles"
    score: float
    age: int
    r: float | None = None
    tests: int = 0  # times price came to the level and turned away (a thinning wall)
    path: str | None = None  # volume on the way from T1: "thin" | "heavy" | "normal"


class TargetPick(BaseModel):
    final: RankedLevel | None = None
    steps: list[RankedLevel] = []


def _period_keys(minutes: int) -> list[str]:
    if minutes >= 7 * 1440:
        return ["month"]
    if minutes >= 1440:
        return ["week", "month"]
    return ["day", "week", "month"]


def _key(c: Candle, period: str):
    d = c.ts.astimezone(IST).date()
    if period == "day":
        return d
    if period == "week":
        return d.isocalendar()[:2]
    return d.year, d.month


def period_levels(candles: list[Candle], minutes: int, tol_pct: float = 0.1) -> list[LiqLevel]:
    """High and low of every completed day / week / month, live from the next period's first candle until a candle
    trades beyond it by more than the tolerance."""
    out: list[LiqLevel] = []
    tol = tol_pct / 100
    n = len(candles)
    for period in _period_keys(minutes):
        groups: list[list[int]] = []
        prev = object()
        for i, c in enumerate(candles):
            k = _key(c, period)
            if k != prev:
                groups.append([i, i])
                prev = k
            else:
                groups[-1][1] = i
        # The first period may be cut off by the data start and the last one is still open: skip both.
        for g, (a, b) in enumerate(groups[:-1]):
            if g == 0:
                continue
            start = groups[g + 1][0]
            hi = max(c.high for c in candles[a:b + 1])
            lo = min(c.low for c in candles[a:b + 1])
            end_hi = next((t for t in range(start, n) if candles[t].high > hi * (1 + tol)), None)
            end_lo = next((t for t in range(start, n) if candles[t].low < lo * (1 - tol)), None)
            t = _PERIOD_TAG[period]
            out.append(LiqLevel(side="buy_side", level=round(hi, 2), scope="external", tag=f"{t}H", name=f"{period} high",
                                tf_rank=2 + _PERIOD_RANK[period], start_index=start, end_index=end_hi, period=period, period_end=b))
            out.append(LiqLevel(side="sell_side", level=round(lo, 2), scope="external", tag=f"{t}L", name=f"{period} low",
                                tf_rank=2 + _PERIOD_RANK[period], start_index=start, end_index=end_lo, period=period, period_end=b))
    return out


def pool_levels(pools) -> list[LiqLevel]:
    """Swing and equal-high / low pools: equal, intermediate and major are external; minor swings are internal."""
    out = []
    for p in pools:
        if getattr(p, "status", "active") == "merged":
            continue
        buy = p.side == "buy_side"
        kind, sig = getattr(p, "kind", "swing"), getattr(p, "significance", "intermediate")
        touches = getattr(p, "touches", 1)
        if kind == "equal":
            tag, name = f"{'EQH' if buy else 'EQL'}×{touches}", f"equal {'highs' if buy else 'lows'} ×{touches}"
        else:
            hl = "high" if buy else "low"
            tag, name = (f"Swing {hl}", f"{sig} swing {hl}") if sig != "minor" else (f"minor {hl}", f"minor swing {hl}")
        external = kind == "equal" or sig != "minor"
        out.append(LiqLevel(side=p.side, level=p.level, scope="external" if external else "internal", tag=tag, name=name,
                            tf_rank=_SIG.get(sig, 1), touches=touches, start_index=p.start_index, end_index=p.end_index))
    return out


def fvg_levels(fvgs) -> list[LiqLevel]:
    """Gaps left against a move are internal liquidity in its way: a bearish FVG above price for a long (its bottom
    is the first fill), a bullish FVG below for a short."""
    out = []
    for g in fvgs:
        bear = g.direction == "bearish"
        end = getattr(g, "touch_index", None)
        inv = getattr(g, "invalidated_index", None)
        end = min(x for x in (end, inv) if x is not None) if (end is not None or inv is not None) else None
        out.append(LiqLevel(side="buy_side" if bear else "sell_side", level=g.bottom if bear else g.top, scope="internal",
                            tag="FVG", name="unfilled gap", tf_rank=0, start_index=getattr(g, "known_index", g.index + 1), end_index=end))
    return out


def build_levels(candles: list[Candle], minutes: int | None, pools, fvgs, tol_pct: float = 0.1) -> list[LiqLevel]:
    lv = pool_levels(pools) + fvg_levels(fvgs)
    if minutes:
        lv += period_levels(candles, minutes, tol_pct)
    return lv


def _live(levels: list[LiqLevel], at: int) -> list[LiqLevel]:
    return [x for x in levels if x.start_index <= at and (x.end_index is None or x.end_index > at)]


def _latest_periods(levels: list[LiqLevel], at: int) -> dict[str, int]:
    """Last candle of the most recent completed day / week / month as of `at`: that period is the "previous" one."""
    latest: dict[str, int] = {}
    for x in levels:
        if x.period and x.start_index <= at:
            latest[x.period] = max(latest.get(x.period, -1), x.period_end or -1)
    return latest


def _words(m: LiqLevel, latest: dict[str, int]) -> tuple[str, str]:
    """Tag and plain name; period levels say whether they are the previous period's (PWH) or an older one."""
    if not m.period:
        return m.tag, m.name
    prev = latest.get(m.period) == m.period_end
    tag = ("P" + m.tag) if prev else m.period.capitalize() + " " + m.name.split()[-1]
    return tag, ("previous " if prev else "older ") + m.name


def _cluster(cands: list[LiqLevel], bull: bool, tol: float, at: int, latest: dict[str, int]) -> list[dict]:
    """Levels within the tolerance of each other are one pool: tags stack, the outermost price is the level."""
    cands = sorted(cands, key=lambda x: x.level if bull else -x.level)
    out: list[dict] = []
    for x in cands:
        if out and abs(x.level - out[-1]["price"]) <= tol * x.level:
            cl = out[-1]
            cl["members"].append(x)
            cl["price"] = max(cl["price"], x.level) if bull else min(cl["price"], x.level)
        else:
            out.append({"price": x.level, "members": [x]})
    for cl in out:
        ms = cl["members"]
        ext = [m for m in ms if m.scope == "external"]
        cl["scope"] = "external" if ext else "internal"
        # Strongest read first; "previous" only for the period just before the current one.
        ms.sort(key=lambda m: (-m.tf_rank, -m.touches))
        # One period read per pool (a month high is also some week's high) and one swing read: the strongest of each.
        tags, names, kinds = [], [], set()
        for m in ms:
            kind = "period" if m.period else "fvg" if m.tag == "FVG" else "swing"
            if kind in kinds or (kind == "fvg" and ext) or (m.scope == "internal" and ext):
                continue
            kinds.add(kind)
            tag, name = _words(m, latest)
            tags.append(tag)
            names.append(name)
        short = [t for t in tags if not t.startswith("Swing")] or tags  # "Swing high" adds nothing to a period level
        cl["tag"] = " + ".join(short[:2])
        cl["names"] = names[:3]
        cl["tf_rank"] = max(m.tf_rank for m in ms)
        cl["touches"] = max(m.touches for m in ms)
        cl["age"] = at - min(m.start_index for m in ms)
    return out


def _book(cls: list[dict], candles: list[Candle] | None, at: int, bull: bool, beyond: float | None,
          book: BookParams | None, vp: VolumeParams | None) -> None:
    """Adds the tests each level has held (fatigue) and, for targets, the volume on the way from `beyond`."""
    if not candles or book is None or at >= len(candles):
        return
    prof = profile_at(candles, at, vp or VolumeParams(), book) if beyond is not None else None
    for c in cls:
        start = at - c["age"]
        t = count_tests(candles, c["price"], c["price"], "resistance" if bull else "support", start + 1, at, book)
        c["tests"] = len(t.tests)
        if prof is not None:
            pr = path_read(prof, beyond, c["price"], book)
            c["path"] = pr.kind if pr else None
            c["band"] = pr.band if pr else None


def _score(cls: list[dict], side: str, age_full: int, ref: float | None = None, risk: float | None = None,
           book: BookParams | None = None) -> list[RankedLevel]:
    """Timeframe + obviousness (equal touches, stacked reads) + age + path (the nearest clean external level)
    + fatigue (tests held) + volume on the way."""
    first_ext = next((c for c in cls if c["scope"] == "external"), None)
    bp = book or BookParams()
    out = []
    for c in cls:
        obvious = (1 + min(1.0, (c["touches"] - 2) * 0.5)) if c["touches"] >= 2 else 0.0
        stack = 0.5 if len(c["names"]) > 1 else 0.0
        path = 1.0 if c is first_ext else 0.0
        tests, way = c.get("tests", 0), c.get("path")
        f = fatigue(tests, bp)
        tired = bp.fatigue_weight * (1.0 if f == "exhausted" else 0.5 if f == "worn" else 0.0)
        flow = bp.path_weight * (1 if way == "thin" else -1 if way == "heavy" else 0)
        score = round(c["tf_rank"] + obvious + stack + min(1.0, c["age"] / age_full) + path + tired + flow, 2)
        r = round(abs(c["price"] - ref) / risk, 2) if ref is not None and risk else None
        why = ", ".join(c["names"]) + f", untouched {c['age']} candles" + (", nearest clean level" if path else "")
        if f in ("worn", "exhausted"):
            why += f", tested {tests}× ({'likely to give way' if f == 'exhausted' else 'wall thinning'})"
        if way == "thin":
            why += ", thin volume on the way"
        elif way == "heavy" and c.get("band"):
            b = c["band"]
            why += f", heavy volume {b[0]:,.2f}–{b[1]:,.2f} on the way"
        out.append(RankedLevel(price=round(c["price"], 2), side=side, scope=c["scope"], tag=c["tag"], why=why,
                               score=score, age=c["age"], r=r, tests=tests, path=way))
    return out


def rank_targets(levels: list[LiqLevel], at: int, direction: str, beyond: float, ref: float | None, risk: float | None,
                 p: LiquidityRankParams | None = None, tol_pct: float = 0.1, candles: list[Candle] | None = None,
                 book: BookParams | None = None, vp: VolumeParams | None = None) -> TargetPick:
    """Final target and stepping stones for a trade in `direction`, as known at candle `at`, beyond price `beyond`
    (T1, the leg's extreme). With `candles`, fatigue and the volume on the way (from candles up to `at`) count too."""
    p = p or LiquidityRankParams()
    bull = direction == "bullish"
    side = "buy_side" if bull else "sell_side"
    live = _live(levels, at)
    # The period each level type was last completed before `at`, to call it "previous".
    latest = _latest_periods(levels, at)
    cands = [x for x in live if x.side == side and ((x.level > beyond) if bull else (x.level < beyond))]
    if not cands:
        return TargetPick()
    cls = _cluster(cands, bull, tol_pct / 100, at, latest)
    _book(cls, candles, at, bull, beyond, book, vp)
    ranked = _score(cls, side, p.age_full, ref, risk, book)
    ext = [x for x in ranked if x.scope == "external"]
    ok = [x for x in ext if x.r is None or x.r <= p.max_target_r]
    dist = lambda x: abs(x.price - beyond)  # noqa: E731
    if ok:
        final = max(ok, key=lambda x: (x.score, -dist(x)))
    elif ext:
        final = min(ext, key=dist)
    else:
        final = min(ranked, key=dist)
    between = [x for x in ranked if x is not final and dist(x) < dist(final)]
    steps = sorted(sorted(between, key=lambda x: -x.score)[:p.stepping_stones], key=dist)
    return TargetPick(final=final, steps=steps)


def swept_scope(levels: list[LiqLevel], sweep, pools) -> tuple[str, str]:
    """Was the swept level external (a real stop run) or only internal (inducement)? Returns (scope, short tag)."""
    side = sweep.side if hasattr(sweep, "side") else ("sell_side" if sweep.direction == "bullish" else "buy_side")
    k = sweep.index
    taken = [x for x in levels if x.period and x.side == side and x.end_index == k]
    if taken:
        best = max(taken, key=lambda x: x.tf_rank)
        return "external", _words(best, _latest_periods(levels, k))[0]
    pid = getattr(sweep, "pool_id", None)
    pool = next((q for q in pools if getattr(q, "id", None) == pid), None) if pid is not None else None
    if pool is None:
        return "external", ""  # unknown source: don't block on it
    lv = pool_levels([pool])
    if not lv:
        return "external", ""
    return lv[0].scope, lv[0].tag


def current_levels(levels: list[LiqLevel], at: int, price: float, tol_pct: float = 0.1, per_side: int = 4,
                   age_full: int = 40, candles: list[Candle] | None = None, book: BookParams | None = None) -> list[RankedLevel]:
    """Untaken levels on both sides of the last price, ranked, for the Liquidity overlay (a few per side)."""
    out: list[RankedLevel] = []
    live = _live(levels, at)
    latest = _latest_periods(levels, at)
    for bull in (True, False):
        side = "buy_side" if bull else "sell_side"
        cands = [x for x in live if x.side == side and ((x.level > price) if bull else (x.level < price))]
        if not cands:
            continue
        cls = _cluster(cands, bull, tol_pct / 100, at, latest)
        _book(cls, candles, at, bull, None, book, None)
        pick = _score(cls, side, age_full, book=book)
        ext = sorted([x for x in pick if x.scope == "external"], key=lambda x: -x.score)[:per_side]
        out += sorted(ext, key=lambda x: x.price)
    return out
