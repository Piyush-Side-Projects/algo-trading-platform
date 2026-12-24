"""When to be in the market, and with how much: the live setup with one lever at a time, then together (lab.py, Nifty 500 list
and each narrower one).

Every evening is one of three kinds, read from that evening's closes only:
- strong: the Nifty 50 is above its 50-day average and at least half of the Nifty 500 stocks are above their 200-day (about
  40-week) average;
- weak: neither is true;
- choppy: one of the two.
Both limits are the plain middle, not values picked because they fitted the past. The live setup never buys while the Nifty 50 is
under its 50-day average, so weak evenings are already cash for new buys.

`LEVERS` stay few on purpose: each is one idea with one setting.
"""
from __future__ import annotations

import random
from bisect import bisect_left, bisect_right
from statistics import fmean, median

from pydantic import BaseModel

from app.backtest.rules import BY_KEY, RuleSet
from app.backtest.simulate import RiskParams, Result, simulate
from app.backtest.strong import BIT, KNOWN, MOST200
from app.backtest.report import SLIPPAGE_PCT, views_of
from app.report.report import max_drawdown_pct

KINDS = ("strong", "choppy", "weak")
WIDER = 1.5  # x the usual distance of the stop-loss
BEST_OF_SECTOR = 3
FOLLOW = 60  # sessions a breakout is followed
TRIES = 30
LEVERS = {
    "live": "The live setup",
    "cash": "Buy only in a strong market",
    "out": "Buy only in a strong market, sell everything in a weak one",
    "less": "Half the risk and half the money per stock in a choppy market",
    "wide": "Stop-loss 1.5x as far in a choppy market, fewer shares for the same risk",
    "sector": "In a choppy market only stocks of leading sectors",
    "best": "Only the 3 strongest stocks of each sector",
    "more": "Double risk in a strong market",
    "careful": "Together: choppy = half, wider stop, leading sectors and their 3 strongest; weak = cash",
    "full": "The same, with double risk in a strong market",
}


class LeverRow(BaseModel):
    key: str
    label: str
    trades: int
    return_pct: float
    first_half_pct: float
    second_half_pct: float
    max_drawdown_pct: float | None
    random_pct: float | None = None  # the middle of TRIES runs with each evening's calls in a random order


class KindRow(BaseModel):
    """What followed on the evenings of one kind, in one half of the period."""
    kind: str
    half: int
    evenings: int
    nifty_pct: float  # what the Nifty 50 made on the sessions after them, added up
    stock_pct: float  # the average stock, the same way
    calls: int
    up_pct: float | None  # of the breakouts: rose 20% before falling 10% within FOLLOW sessions
    stopped_pct: float | None  # fell to the usual stop-loss first, before gaining as much as was risked
    wide_stopped_pct: float | None  # the same with the wider stop-loss
    leading_up_pct: float | None  # up_pct in leading sectors
    other_up_pct: float | None
    best_up_pct: float | None  # up_pct of the 3 strongest of a sector
    sectors: list[str] = []  # the sectors that made most on those sessions


def kinds(market: dict[str, int]) -> dict[str, str]:
    return {d: KINDS[2 - bool(m & BIT["nifty50"]) - bool(m & MOST200)] for d, m in market.items()}


def best_of_sector(stocks: list[dict]) -> dict[str, set[str]]:
    """day -> symbols of the strongest BEST_OF_SECTOR stocks of every sector over 3 months. A stock without a sector counts as one of its own."""
    rows: dict[str, dict[str, list]] = {}
    for s in stocks:
        for i in range(63, len(s["c"])):
            rows.setdefault(s["days"][i], {}).setdefault(s.get("sector") or s["symbol"], []).append((s["c"][i] / s["c"][i - 63], s["symbol"]))
    return {d: {sym for group in by.values() for _, sym in sorted(group, reverse=True)[:BEST_OF_SECTOR]} for d, by in rows.items()}


def _wider(sig: list) -> list:
    return [*sig[:2], round(sig[1] - WIDER * (sig[1] - sig[2]), 2), *sig[3:]]


def lever(key: str, views: list[dict], kind: dict[str, str], top: dict[str, set[str]]) -> tuple[list[dict], dict[str, float], dict[str, float], set[str]]:
    """(the calls left, share of the usual risk per evening, share of the usual largest position, evenings on which everything is sold)."""
    choppy = lambda d: kind.get(d, "weak") != "strong"
    both = key in ("careful", "full")
    out = []
    for v in views:
        signals = {}
        for d, x in v["signals"].items():
            if key in ("cash", "out") and choppy(d) or both and kind.get(d) == "weak":
                continue
            if (key == "sector" or both) and choppy(d) and not v["signs"][bisect_left(v["days"], d)] & BIT["sector"]:
                continue
            if (key == "best" or both and choppy(d)) and v["symbol"] not in top.get(d, ()):
                continue
            signals[d] = _wider(x) if (key == "wide" or both) and choppy(d) else x
        out.append({**v, "signals": signals})
    risk = {d: 0.5 if (key == "less" or both) and choppy(d) else 2.0 if key in ("more", "full") and not choppy(d) else 1.0 for d in kind}
    size = {d: min(1.0, x) for d, x in risk.items()}
    return out, risk, size, {d for d, k in kind.items() if k == "weak"} if key == "out" or both else set()


def levers(stocks: list[dict], days: list[str], amount: float, p: RiskParams, market: dict[str, int], rule: RuleSet, tries: int = TRIES) -> list[LeverRow]:
    views = views_of(stocks, rule, days[0], market)
    if None in views:
        return []
    kind, top, mid = kinds(market), best_of_sector(stocks), len(days) // 2
    rows = []
    for key, label in LEVERS.items():
        left, risk, size, out = lever(key, views, kind, top)
        run = lambda v: simulate(v, days, amount, p, rule.min_rr, rule.exit, SLIPPAGE_PCT, rule.slots, scale=(risk, size, out))
        r: Result = run(left)
        values = [v for _, v in r.curve]
        rnd = random.Random(key)
        luck = [run([{**v, "signals": {d: [*x[:6], rnd.random()] for d, x in v["signals"].items()}} for v in left]).curve[-1][1] for _ in range(tries)]
        rows.append(LeverRow(key=key, label=label, trades=len(r.trades), return_pct=round((values[-1] / amount - 1) * 100, 1), first_half_pct=round((values[mid - 1] / amount - 1) * 100, 1),
                             second_half_pct=round((values[-1] / values[mid - 1] - 1) * 100, 1), max_drawdown_pct=max_drawdown_pct([amount, *values]),
                             random_pct=round((median(luck) / amount - 1) * 100, 1) if luck else None))
    return rows


def _follow(s: dict, i: int, up: float, stop: float) -> bool | None:
    """From the open of session i: did it reach `up` before `stop` within FOLLOW sessions? None when neither has happened."""
    for j in range(i, min(i + FOLLOW, len(s["c"]))):
        if s["l"][j] <= stop:
            return False
        if s["h"][j] >= up:
            return True
    return None


def followed(stocks: list[dict], days: list[str], market: dict[str, int], nifty: dict[str, float]) -> list[KindRow]:
    """Every breakout the live setup looks for, also those it may not buy because the Nifty 50 is weak."""
    views = views_of(stocks, BY_KEY["lead.weak50.all"], days[0], market)
    if None in views or not nifty:
        return []
    kind, top, known = kinds(market), best_of_sector(stocks), sorted(nifty)
    place = {d: i for i, d in enumerate(days)}
    mid = len(days) // 2
    moves: dict[tuple[str, int], dict[str, list[float]]] = {}
    for s in stocks:
        a = max(1, bisect_left(s["days"], days[0]))
        for i in range(a, len(s["days"])):
            before = s["days"][i - 1]
            if before in kind and s["days"][i] in place:
                moves.setdefault((kind[before], int(place[s["days"][i]] >= mid)), {}).setdefault(s.get("sector") or "", []).append(s["c"][i] / s["c"][i - 1] - 1)
    calls: dict[tuple[str, int], list[tuple]] = {}
    for v in views:
        for d, x in v["signals"].items():
            i = bisect_right(v["days"], d)
            if d not in place or i >= len(v["days"]):
                continue
            o, risk = v["o"][i], x[1] - x[2]
            calls.setdefault((kind.get(d, "weak"), int(place[d] >= mid)), []).append((
                _follow(v, i, o * 1.2, o * 0.9), _follow(v, i, o + risk, o - risk), _follow(v, i, o + risk, o - WIDER * risk),
                bool(v["signs"][i - 1] & BIT["sector"]), v["symbol"] in top.get(d, ())))
    out = []
    share = lambda xs, want: round(100 * sum(x is want for x in xs) / len(xs), 1) if xs else None
    for half in (0, 1):
        for k in KINDS:
            evenings = [d for d in (days[:mid], days[mid:])[half] if kind.get(d) == k]
            got, by = calls.get((k, half), []), moves.get((k, half), {})
            index = [nifty[known[j]] / nifty[known[j - 1]] - 1 for d in evenings if 0 < (j := bisect_right(known, d)) < len(known)]
            every = [x for xs in by.values() for x in xs]
            count = len(every) / max(1, len(stocks))  # sessions the average stock was in
            ranked = sorted(((fmean(xs), name) for name, xs in by.items() if name), reverse=True)
            out.append(KindRow(kind=k, half=half + 1, evenings=len(evenings), nifty_pct=round(sum(index) * 100, 1), stock_pct=round(fmean(every) * count * 100, 1) if every else 0.0,
                               calls=len(got), up_pct=share([g[0] for g in got], True), stopped_pct=share([g[1] for g in got], False), wide_stopped_pct=share([g[2] for g in got], False),
                               leading_up_pct=share([g[0] for g in got if g[3]], True), other_up_pct=share([g[0] for g in got if not g[3]], True), best_up_pct=share([g[0] for g in got if g[4]], True),
                               sectors=[f"{name} {x * count * 100:+.0f}%" for x, name in ranked[:4]]))
    return out
