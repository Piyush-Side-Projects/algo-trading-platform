"""What the big rises had in common, and which way of buying and selling would have worked best.

Worked out by the backtest job for every period and index with AMOUNT to start with (it is too much work for the API), and
shown on the Test tab. Three guards against a result that only fits the past:
- a sign is judged on every evening a stock had it, not only on those before a rise (`up_pct`), in both halves of the period;
- combinations are ranked by their weaker half;
- the combination that was best in the first half is shown with what it made in the second half, which it was not picked on.

A setup gives far more calls than there is money for, so which ones were bought is partly luck: `_luck` replays the best
setups with the calls of each evening picked in random order, and again with some calls missed.
"""
from __future__ import annotations

import random
from collections import Counter
from itertools import combinations
from statistics import quantiles

from pydantic import BaseModel

from app.backtest import rallies
from app.backtest.report import SLIPPAGE_PCT, Count, RuleRow, period, rule_row, views_of
from app.backtest.rules import BUYS, BY_KEY, COMBOS
from app.backtest.setups import FALLEN, dips
from app.backtest.simulate import simulate
from app.backtest.strong import KNOWN, SIGNS, ahead
from app.risk.rules import RiskParams

AMOUNT = 100_000
PERIODS = (3, 6, 12, 24)
STARTED = 1.05  # a rise is looked at on the first evening it closed 5% above its low: before that nobody can tell
MIN_TRADES = 30
MOST_DIPS, REBOUND = 6, 1.20
MIN_DAYS = 200  # evenings in each half a set of signs needs to be judged
ROWS, GROUPS = 12, 8
TRIES, MISSED, LUCK_ROWS = 50, 0.2, 3
WATCHED = ("wide.avg50.breadth", "lead.avg50.nifty50", "mom.rank.all")  # the setups being considered: always in the luck check


class SignRow(BaseModel):
    label: str
    rallies_pct: float  # of the rises, how many had it as they started
    all_pct: float  # of all evenings, how many had it
    up_pct: float | None  # of the evenings with it, how often +20% came before -10%
    first_half_pct: float | None
    second_half_pct: float | None


class DipRow(BaseModel):
    """What followed the n-th dip of fallen stocks (setups.dips), looked at on the evening they turned up from it."""
    dip: int  # MOST_DIPS = that many or more
    cases: int
    fallen_pct: float  # below the last high at the dip, on average
    turned_pct: float | None  # rose 20% from the dip before going under it, of the cases that did either
    first_half_pct: float | None
    second_half_pct: float | None
    share_pct: float | None  # of all falls that turned, how many did at this dip


class Spread(BaseModel):
    """The return of TRIES replays: 1 in 10 was under `low`, 1 in 10 over `high`."""
    low: float
    middle: float
    high: float
    won_pct: float  # of the replays, how many made money


class LuckRow(BaseModel):
    key: str
    label: str
    return_pct: float  # as tested: the setup's own order, no call missed
    order: Spread  # each evening's calls in random order
    missed: Spread  # own order, but MISSED of the calls never bought


class Lab(BaseModel):
    amount: float = AMOUNT
    rallies: int = 0  # rises that could be looked at as they started
    up_pct: float | None = None  # the same chance on any evening
    signs: list[SignRow] = []
    groups: list[SignRow] = []  # two or three signs together
    started: list[Count] = []  # rises by the month of their low
    tried: int = 0
    passed: int = 0  # made money in both halves with MIN_TRADES trades
    combos: list[RuleRow] = []
    ideas: list[RuleRow] = []  # every way to buy with its best way to sell and market
    dips: list[DipRow] = []
    average_dips: float | None = None  # the dip at which the falls that turned did so
    today: RuleRow | None = None
    widest: RuleRow | None = None  # of those that passed, the one with buys in the most rises
    picked: RuleRow | None = None  # best of the first half, with MIN_TRADES / 2 trades or more
    luck: list[LuckRow] = []


def _pct(a: int, b: int) -> float | None:
    return round(a / b * 100, 1) if b else None


def build(bundle: dict, months: int, universe: str, params: RiskParams | None = None) -> Lab:
    p = params or RiskParams()
    stocks, days, _ = period(bundle, months, universe)
    found = [(s, x) for s in stocks for x in rallies.find(s["h"], s["l"]) if days[0] <= s["days"][x.lo] <= days[-1]]
    out = Lab()
    _signs(out, stocks, days, found)
    _dips(out, stocks, days)
    rows = []
    for rule in COMBOS:
        row = rule_row(rule, stocks, days, AMOUNT, p, found, bundle["market"])
        if row:
            rows.append(row)
    out.tried = len(rows)
    out.today = next((r for r in rows if r.key == "now.today.all"), None)
    enough = [r for r in rows if r.trades >= MIN_TRADES]
    good = [r for r in enough if min(r.first_half_pct, r.second_half_pct) > 0]
    out.passed, out.widest = len(good), max(good, key=lambda r: (r.rallies_bought, r.net_profit), default=None)
    weaker = lambda r: min(r.first_half_pct, r.second_half_pct)
    out.combos = sorted(enough or rows, key=lambda r: -weaker(r))[:ROWS]
    of = {b: [r for r in rows if r.key.startswith(f"{b}.")] for b in BUYS}
    out.ideas = sorted((max(x, key=lambda r: (r.trades >= MIN_TRADES, r.trades > 0, weaker(r))) for x in of.values() if x), key=lambda r: -weaker(r))
    _full_risk(out, stocks, days, p, bundle["market"])
    out.picked = max((r for r in rows if r.first_half_trades * 2 >= MIN_TRADES), key=lambda r: r.first_half_pct, default=None)
    _luck(out, stocks, days, p, bundle["market"], rows)
    return out


def _spread(returns: list[float]) -> Spread:
    tenths = quantiles(returns, n=10, method="inclusive")
    return Spread(low=round(tenths[0], 1), middle=round(tenths[4], 1), high=round(tenths[8], 1), won_pct=round(sum(r > 0 for r in returns) / len(returns) * 100, 0))


def _luck(out: Lab, stocks: list[dict], days: list[str], p: RiskParams, market: dict[str, int], rows: list[RuleRow]) -> None:
    best = [r for r in out.ideas if r.trades >= MIN_TRADES and r.return_pct > 0][:LUCK_ROWS]
    for r in best + [r for r in rows if r.key in WATCHED and r not in best]:
        rule = BY_KEY[r.key]
        views = views_of(stocks, rule, days[0], market)
        rnd = random.Random(r.key)  # the same result on every run

        def replay(change) -> float:
            changed = [{**v, "signals": {d: y for d, x in v["signals"].items() if (y := change(x))}} for v in views]
            res = simulate(changed, days, AMOUNT, p, rule.min_rr, rule.exit, SLIPPAGE_PCT, rule.slots)
            return (res.curve[-1][1] / AMOUNT - 1) * 100

        out.luck.append(LuckRow(key=r.key, label=r.label, return_pct=r.return_pct,
                                order=_spread([replay(lambda x: [*x[:6], rnd.random()]) for _ in range(TRIES)]),
                                missed=_spread([replay(lambda x: x if rnd.random() >= MISSED else None) for _ in range(TRIES)])))


def _full_risk(out: Lab, stocks: list[dict], days: list[str], p: RiskParams, market: dict[str, int]) -> None:
    p = p.model_copy(update={"halve_after_losses": 0})
    for r in out.ideas:
        same = rule_row(BY_KEY[r.key], stocks, days, AMOUNT, p, [], market)
        r.full_risk_pct = same.return_pct if same else None


def _dips(out: Lab, stocks: list[dict], days: list[str]) -> None:
    middle = days[len(days) // 2]
    seen: dict[int, list[tuple[bool, float, bool | None]]] = {}  # dip -> (second half, fallen, turned)
    for s in stocks:
        thin = set(s["thin"])
        for i, n, low, peak in dips(s["h"], s["l"], s["c"]):
            d = s["days"][i]
            if low > peak * FALLEN or d in thin or not days[0] <= d <= days[-1]:
                continue
            turned = None
            for j in range(i + 1, len(s["c"])):
                if s["l"][j] < low or s["h"][j] >= low * REBOUND:
                    turned = s["l"][j] >= low
                    break
            seen.setdefault(min(n, MOST_DIPS), []).append((d >= middle, 1 - low / peak, turned))
    turns = {n: sum(t is True for _, _, t in x) for n, x in seen.items()}
    total = sum(turns.values())
    for n, x in sorted(seen.items()):
        known = [(h, t) for h, _, t in x if t is not None]
        half = lambda h: _pct(sum(t for a, t in known if a == h), sum(a == h for a, _ in known))
        out.dips.append(DipRow(dip=n, cases=len(x), fallen_pct=round(sum(f for _, f, _ in x) / len(x) * 100, 1), turned_pct=_pct(sum(t for _, t in known), len(known)),
                               first_half_pct=half(False), second_half_pct=half(True), share_pct=_pct(turns[n], total)))
    out.average_dips = round(sum(n * k for n, k in turns.items()) / total, 1) if total else None


def _signs(out: Lab, stocks: list[dict], days: list[str], found: list[tuple[dict, rallies.Rally]]) -> None:
    middle = days[len(days) // 2]
    # (signs, half) -> evenings, and of those with an outcome: how many, how many rose
    seen: Counter = Counter()
    known: Counter = Counter()
    rose: Counter = Counter()
    for s in stocks:
        for i, d in enumerate(s["days"]):
            bits = s["signs"][i]
            if not bits & KNOWN or not days[0] <= d <= days[-1]:
                continue
            key = (bits, d >= middle)
            seen[key] += 1
            up = ahead(s["h"], s["l"], s["c"], i)
            if up is not None:
                known[key] += 1
                rose[key] += up
    starts = []
    for s, x in found:
        i = next((i for i in range(x.lo, x.hi + 1) if s["c"][i] >= x.low * STARTED), None)
        if i is not None and s["signs"][i] & KNOWN:
            starts.append(s["signs"][i])
    out.rallies = len(starts)
    months = Counter(s["days"][x.lo][:7] for s, x in found)
    out.started = [Count(label=m, count=months[m]) for m in sorted(months)]
    total = sum(seen.values())
    out.up_pct = _pct(sum(rose.values()), sum(known.values()))

    def row(mask: int, label: str) -> tuple[SignRow, int]:
        n = [sum(c for (b, h), c in known.items() if h == half and b & mask == mask) for half in (False, True)]
        r = [sum(c for (b, h), c in rose.items() if h == half and b & mask == mask) for half in (False, True)]
        return SignRow(label=label, rallies_pct=_pct(sum(b & mask == mask for b in starts), len(starts)) or 0.0,
                       all_pct=_pct(sum(c for (b, _), c in seen.items() if b & mask == mask), total) or 0.0, up_pct=_pct(sum(r), sum(n)),
                       first_half_pct=_pct(r[0], n[0]), second_half_pct=_pct(r[1], n[1])), min(n)

    single = [row(1 << i, label)[0] for i, (_, label) in enumerate(SIGNS)]
    out.signs = sorted(single, key=lambda x: -(x.up_pct or 0))
    groups = []
    for size in (2, 3):
        for picked in combinations(range(len(SIGNS)), size):
            x, least = row(sum(1 << i for i in picked), " + ".join(SIGNS[i][1] for i in picked))
            if least >= MIN_DAYS:
                groups.append(x)
    out.groups = sorted(groups, key=lambda x: -min(x.first_half_pct or 0, x.second_half_pct or 0))[:GROUPS]


