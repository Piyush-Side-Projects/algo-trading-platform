"""What the big rises had in common, and which way of buying and selling would have worked best.

Worked out by the backtest job for every period and index with AMOUNT to start with (it is too much work for the API), and
printed in its log (jobs/backtest.py _headline): this is where a setup proves itself before it is shown on the Test tab. Three guards against a result that only fits the past:
- a sign is judged on every evening a stock had it, not only on those before a rise (`up_pct`), in both halves of the period;
- combinations are ranked by their weaker half;
- the combination that was best in the first half is shown with what it made in the second half, which it was not picked on.

A setup gives far more calls than there is money for, so which ones were bought is partly luck: `_luck` replays the best
setups with the calls of each evening picked in random order, and again with some calls missed.
"""
from __future__ import annotations

import random
from bisect import bisect_left, bisect_right
from collections import Counter
from itertools import combinations
from statistics import quantiles

from pydantic import BaseModel

from app.backtest import avoid, calm, footprints, rallies, regimes, stay, value_test, volume_test
from app.backtest.report import COMPARED, SLIPPAGE_PCT, Count, RuleRow, period, rule_row, views_of
from app.backtest.rules import BUYS, BY_KEY, COMBOS, RANKED, RANKINGS
from app.backtest.setups import ENTRIES, FALLEN, UNDER, dips
from app.backtest.simulate import simulate
from app.backtest.strong import BIT, BULLISH, EARLY, KNOWN, LEAD_RS, SIGNS, WEEK, ahead
from app.config import settings
from app.report.report import max_drawdown_pct
from app.risk.rules import RiskParams

AMOUNT = 100_000
PERIODS = (3, 6, 12, 24)
# part -> (periods, the fields of Lab it fills)
EXTRAS = {"calm": ((24,), ("calmer",)), "proof": ((24,), ("proof",)), "profile": ((24,), ("profile",)), "value": ((24,), ("value",)), "avoided": ((24,), ("avoided",)), "market": ((12, 24), ("levers", "kinds", "gauged", "gauges"))}
STARTED = 1.05  # a rise is looked at on the first evening it closed 5% above its low: before that nobody can tell
MIN_TRADES = 30
MOST_DIPS, REBOUND = 6, 1.20
MIN_DAYS = 200  # evenings in each half a set of signs needs to be judged
ROWS, GROUPS = 12, 8
LARGE_TRIED = ("surge.weak50.all", "wide.weak50.nifty50", "lead.week40.nifty50", "momw.rank.nifty50", "mom.rank.all")
QUICK = 15  # sessions: a buy stopped out this soon was a failed breakout
TRIES, MISSED, LUCK_ROWS = 50, 0.2, 3
WATCHED = ("lead.avg50.nifty50", "lead.weak50.nifty50", "lead.week40.nifty50", "mom.rank.all", "mom.cash200.all", "momw.cash200.all")  # the setups being considered: always in the luck check
# side by side: each of these buys with every market check and cash rule, always with the same way to sell
CHECKED = {**dict.fromkeys(("lead", "top", "wide"), "avg50"), **dict.fromkeys(RANKINGS, "rank")}
AMOUNTS, EXTRA = (50_000, 100_000, 150_000, 200_000), 100_000
FOLLOW = 120  # sessions a recovery is followed
BEFORE = 10  # sessions before the low of a rise in which the signs of large buyers are looked for
AFTER = 60  # sessions a losing trade is followed after its sale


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


class LossRow(BaseModel):
    """What became of the losing trades of a setup. The three shares add up to 100."""
    key: str
    label: str
    losers: int
    was_up_pct: float  # was up by what it risked before it turned into a loss: sold too late
    rose_later_pct: float  # not that, but rose 10% above the buy within AFTER sessions of the sale: bought too early, or stopped too tightly
    fell_pct: float  # neither: the wrong stock
    stop_pct: float  # how far under the buy the first stop was, on average
    lost_pct: float  # the average loss of the price paid


class MoneyRow(BaseModel):
    """A setup with other amounts, and with EXTRA put in only while the market is BULLISH (looked at once a week)."""
    key: str
    label: str
    returns: list[float]  # % for each of AMOUNTS
    base_profit: float  # rupees on AMOUNT
    base_year_pct: float  # the same a year, in % of the money in
    base_drawdown_pct: float | None
    times: int  # the extra money went in
    in_pct: float  # of the sessions, how many it was in
    extra_profit: float  # what it added to the profit
    extra_year_pct: float | None  # the same a year, in % of the extra money for as long as it was in
    drawdown_pct: float | None  # with the extra money; payments in and out are not a rise or a fall


class BottomRow(BaseModel):
    """What followed a sign of a bottom (setups.bottoms) in fallen stocks."""
    key: str
    cases: int
    above_pct: float  # how far above the low the buy was
    held_pct: float | None  # rose 20% from the low before going under it, of the cases that did either
    needs_pct: float  # how often that has to happen to break even, before charges, when it is sold there
    first_half_pct: float | None
    second_half_pct: float | None
    timed_pct: float | None  # the same, only with the Nifty above its 20-day average
    timed_cases: int
    late_pct: float | None  # of the recoveries that followed, how much was over at the buy
    left_pct: float | None  # and how much the stock still rose after it


class WhyRow(BaseModel):
    """One figure for each half of the period."""
    label: str
    first: float | None
    second: float | None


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
    prints: list[SignRow] = []  # signs of large buyers while the stock was still quiet: rallies_pct is of the evenings just before a rise
    print_groups: list[SignRow] = []  # two or three together, the best of the first half
    prints_up_pct: float | None = None  # the chance on any quiet evening
    stay_dips: list[stay.DipKind] = []  # a rising stock falls under its average: what followed
    stay_exits: list[stay.ExitRow] = []  # the same buys with different ways to sell
    stay_holds: list[stay.HoldRow] = []  # act on the 50-day break, or wait for the 40-week one: the same buys, each on its own
    early_better_pct: float | None = None  # of the buys that had a 50-day break, how often selling there beat waiting
    early_breaks: int = 0
    swap_pct: float = 0  # what selling and buying back costs
    dips: list[DipRow] = []
    average_dips: float | None = None  # the dip at which the falls that turned did so
    today: RuleRow | None = None
    widest: RuleRow | None = None  # of those that passed, the one with buys in the most rises
    picked: RuleRow | None = None  # best of the first half, with MIN_TRADES / 2 trades or more
    luck: list[LuckRow] = []
    bottoms: list[BottomRow] = []
    losses: list[LossRow] = []
    money: list[MoneyRow] = []
    amounts: tuple[float, ...] = AMOUNTS
    extra: float = EXTRA
    early: list[RuleRow] = []  # EARLY and the 20-day high they are compared with, for each market check
    why: list[WhyRow] = []  # the live setup half by half: the market, the trades, and each rule changed alone
    levers: list[regimes.LeverRow] = []  # the live setup with less or more of everything by the state of the market
    gauged: list[regimes.LeverRow] = []  # the live buys, sold both ways, with more or less money by two other gauges
    gauges: list[regimes.GaugeRow] = []
    proof: list[regimes.ProofRow] = []  # the rule that follows recent breakouts, from many start dates
    avoided: avoid.Losses | None = None  # what indicators said before the losing trades
    profile: volume_test.Value | None = None  # buying from a volume profile, alone and with the live setup
    value: value_test.Value | None = None  # good companies bought cheaply, alone and next to the live setup
    calmer: calm.Calm | None = None  # the live setup with fewer failed trades and calmer months, and what that costs
    kinds: list[regimes.KindRow] = []  # what followed in a strong, choppy and weak market
    jumped: list[str] = []  # stocks the live setup owned on a day the price moved like a split or demerger that isn't taken out of the prices
    large: list[str] = []  # the Nifty 50 stocks inside a wider index: were they called, bought, passed over (Nifty 500, 2 years)
    compared: list[RuleRow] = []  # the live setup and what the Test tab shows next to it
    checks: list[RuleRow] = []  # CHECKED with every market check and cash rule


def _mean(xs: list[float]) -> float | None:
    return round(sum(xs) / len(xs), 1) if xs else None


def _pct(a: int, b: int) -> float | None:
    return round(a / b * 100, 1) if b else None


def extra(bundle: dict, months: int, universe: str, part: str) -> dict:
    """The slow checks of the live setup, each worked out in a run of its own (jobs/backtest.py): fields of Lab. Without the random
    orders for a narrower index or a shorter period, where they aren't read."""
    stocks, days, _ = period(bundle, months, universe)
    p, market, nifty, rule = RiskParams(), bundle["market"], bundle.get("nifty") or {}, BY_KEY[settings.live_rule]
    tries = lambda n: n if universe == "nifty500" and months == 24 else 0
    out = Lab()
    if part == "avoided":
        out.avoided = avoid.losses(stocks, days, AMOUNT, p, market, nifty, rule, tries(avoid.TRIES))
    elif part == "profile":
        out.profile = volume_test.run(stocks, days, AMOUNT, p, market, rule, tries(volume_test.TRIES))
    elif part == "value":
        out.value = value_test.run(stocks, days, AMOUNT, p, market, rule, tries(value_test.TRIES))
    elif part == "calm":
        out.calmer = calm.run(stocks, days, AMOUNT, p, market, nifty, rule)
    elif part == "proof":
        out.proof = regimes.proof(stocks, days, AMOUNT, p, market, nifty, rule)
    else:
        out.levers = regimes.levers(stocks, days, AMOUNT, p, market, rule, tries(regimes.TRIES))
        out.kinds = regimes.followed(stocks, days, market, nifty)
        if nifty:
            out.gauged = regimes.gauged(stocks, days, AMOUNT, p, market, nifty, tries(regimes.TRIES))
            out.gauges = regimes.gauge_rows(stocks, days, market, nifty)
    return out.model_dump(include=set(EXTRAS[part][1]))


def build(bundle: dict, months: int, universe: str, params: RiskParams | None = None) -> Lab:
    p = params or RiskParams()
    stocks, days, _ = period(bundle, months, universe)
    found = [(s, x) for s in stocks for x in rallies.find(s["h"], s["l"]) if days[0] <= s["days"][x.lo] <= days[-1]]
    out = Lab()
    _signs(out, stocks, days, found)
    _prints(out, stocks, days, found)
    out.stay_dips, out.swap_pct = stay.dips(stocks, days), stay.swap_pct()
    out.stay_holds, out.early_better_pct, out.early_breaks = stay.holds(stocks, days, bundle["market"])
    out.stay_exits = stay.exits(stocks, days, AMOUNT, p, bundle["market"], bundle.get("nifty") or {})
    _dips(out, stocks, days)
    _bottoms(out, stocks, days, bundle["market"])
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
    _losses(out, stocks, days, p, bundle["market"])
    _money(out, stocks, days, p, bundle["market"])
    _why(out, stocks, days, p, bundle["market"], bundle.get("nifty") or {}, rows)
    if universe == "nifty500" and months == 24:
        named = lambda k: {bundle["stocks"][i]["symbol"] for i in bundle["indices"].get(k, ()) if i in bundle["stocks"]}
        _large(out, stocks, days, p, bundle["market"], bundle.get("nifty") or {}, named("nifty50"), named("nifty100"))
    out.early = [r for r in rows if r.key.split(".")[0] in ("wide", *EARLY) and r.key.split(".")[1:] in (["avg50", "all"], ["avg50", "nifty20"], ["avg50", "breadth"])]
    out.compared = [r for r in rows if r.key in (settings.live_rule, *(k for k, _, _ in COMPARED))]
    out.checks = [r for r in rows for b, x, _ in [r.key.split(".")] if x == CHECKED.get(b) or b in RANKINGS and x in RANKED]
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


def _why(out: Lab, stocks: list[dict], days: list[str], p: RiskParams, market: dict[str, int], nifty: dict[str, float], rows: list[RuleRow]) -> None:
    """Why one half was better than the other for the live setup."""
    rule, mid = BY_KEY[settings.live_rule], len(days) // 2
    halves = (days[:mid], days[mid:])
    views = views_of(stocks, rule, days[0], market)
    if None in views:
        return
    run = lambda v, params=p: simulate(v, days, AMOUNT, params, rule.min_rr, rule.exit, SLIPPAGE_PCT, rule.slots)
    both = lambda r: [(b / a - 1) * 100 for v in ([x for _, x in r.curve],) for a, b in ((AMOUNT, v[mid - 1]), (v[mid - 1], v[-1]))]
    show = lambda label, xs: out.why.append(WhyRow(label=label, first=None if xs[0] is None else round(xs[0], 1), second=None if xs[1] is None else round(xs[1], 1)))
    mean = lambda xs: sum(xs) / len(xs) if xs else None

    res = run(views)
    show("live setup %", both(res))
    known = sorted(nifty)
    at = lambda d: nifty[known[max(0, bisect_left(known, d) - 1)]]  # the close before d
    show("Nifty 50 %", [(b / a - 1) * 100 if a and b else None for a, b in ((at(days[0]), at(days[mid])), (at(days[mid]), nifty.get(days[-1])))] if nifty else [None, None])
    moves = []
    for h in halves:
        spans = [(max(0, bisect_left(s["days"], h[0]) - 1), bisect_left(s["days"], h[-1])) for s in stocks]
        moves.append(sorted((s["c"][b] / s["c"][a] - 1) * 100 for s, (a, b) in zip(stocks, spans) if b < len(s["days"]) and s["days"][a] <= h[0] and a < b and s["c"][a]))
    show("stocks, average %", [mean(x) for x in moves])
    show("stocks, middle %", [x[len(x) // 2] if x else None for x in moves])
    show("stocks that rose %", [mean([100.0 * (y > 0) for y in x]) for x in moves])
    show("evenings that allow buying %", [mean([100.0 * bool(market.get(d, 0) & BIT["nifty50"]) for d in h]) for h in halves])

    index = {d: i for i, d in enumerate(days)}
    by = {s["symbol"]: s for s in stocks}
    held = [0.0, 0.0]
    trades: tuple[list, list] = ([], [])
    for t in res.trades:
        trades[index[t.opened] >= mid].append(t)
        s, sold = by[t.symbol], {x["date"]: x["shares"] for x in t.exits}
        n = t.shares
        for d in days[index[t.opened]:index[t.closed] if t.closed else None]:
            n -= sold.get(d, 0)
            i = bisect_left(s["days"], d)
            if i < len(s["days"]) and s["days"][i] == d:
                held[index[d] >= mid] += n * s["c"][i] / res.curve[index[d]][1] * 100
        a, b = bisect_left(s["days"], t.opened), bisect_right(s["days"], t.closed or days[-1])
        out.jumped += [f"{t.symbol} {s['days'][i]} {(s['c'][i] / s['c'][i - 1] - 1) * 100:+.0f}% {(t.gross(res.marks.get(t.symbol, 0.0)) - t.charges.total) / AMOUNT * 100:+.1f}"
                       for i in range(a + 1, b) if not 0.78 < s["c"][i] / s["c"][i - 1] < 1.25]
    show("money in stocks %", [x / len(h) for x, h in zip(held, halves)])
    show("trades", [float(len(x)) for x in trades])
    gain = lambda t: (t.gross(res.marks.get(t.symbol, 0.0)) - t.charges.total) / AMOUNT * 100
    show("trades that won %", [mean([100.0 * (gain(t) > 0) for t in x if t.closed]) for x in trades])
    quick = lambda t: t.closed and t.reason == "stop" and index[t.closed] - index[t.opened] <= QUICK
    show(f"stopped out within {QUICK} sessions, share of trades %", [mean([100.0 * bool(quick(t)) for t in x]) for x in trades])
    show("lost on those, % of the start", [sum(gain(t) for t in x if quick(t)) for x in trades])
    show("lost on all other losers", [sum(g for t in x if not quick(t) and (g := gain(t)) <= 0) for x in trades])
    show("made on the 5 best trades", [sum(sorted((gain(t) for t in x), reverse=True)[:5]) for x in trades])
    show("made on the other winners", [sum(sorted((g for t in x if (g := gain(t)) > 0), reverse=True)[5:]) for x in trades])
    show("charges", [-sum(t.charges.total for t in x) / AMOUNT * 100 for x in trades])

    show("full risk after losses %", both(run(views, p.model_copy(update={"halve_after_losses": 0}))))
    rnd = random.Random(rule.key)
    order = [both(run([{**v, "signals": {d: [*x[:6], rnd.random()] for d, x in v["signals"].items()}} for v in views])) for _ in range(TRIES)]
    show("calls bought in a random order, middle %", [sorted(x[i] for x in order)[TRIES // 2] for i in (0, 1)])
    buy, exit, check = rule.key.split(".")
    for r in rows:
        b, x, m = r.key.split(".")
        if (b, m) == (buy, check) and x != exit or (b, x) == (buy, exit) and m != check or (x, m) == (exit, check) and b != buy:
            show(f"{r.key} %", [r.first_half_pct, r.second_half_pct])


def _large(out: Lab, stocks: list[dict], days: list[str], p: RiskParams, market: dict[str, int], nifty: dict[str, float], big: set[str], hundred: set[str]) -> None:
    """Why the live setup makes little of large companies, and what else could. big, hundred: symbols of the Nifty 50 and 100."""
    rule, mid = BY_KEY[settings.live_rule], len(days) // 2
    views = views_of(stocks, rule, days[0], market)
    free = views_of(stocks, BY_KEY[rule.key.rsplit(".", 1)[0] + ".all"], days[0], market)  # the same calls without the Nifty check
    if None in views or None in free or not nifty:
        return
    sim = lambda v, r, amount=AMOUNT: simulate(v, days, amount, p, r.min_rr, r.exit, SLIPPAGE_PCT, r.slots)
    res = sim(views, rule)
    index = {d: i for i, d in enumerate(days)}
    gain = lambda t: t.gross(res.marks.get(t.symbol, 0.0)) - t.charges.total
    say = out.large.append
    for n, h in enumerate((days[:mid], days[mid:])):
        span, rises = set(h), []
        for name, group in (("Nifty 50", big), ("rest of the Nifty 100", hundred - big), ("others", {s["symbol"] for s in stocks} - hundred)):
            at_high = strong = volume = calls = allowed = 0
            for s, v, f in zip(stocks, views, free):
                if s["symbol"] not in group:
                    continue
                for d, x in zip(s["days"], s["signs"]):
                    if d in span and x & KNOWN and x & BIT["new_high"]:
                        at_high += 1
                        strong += bool(x & BIT["rs3"])
                        volume += bool(x & BIT["rs3"] and x & BIT["volume"])
                mine, any_market = sum(d in span for d in v["signals"]), sum(d in span for d in f["signals"])
                calls, allowed = calls + any_market, allowed + mine
                i, j = bisect_left(s["days"], h[0]) - 1, bisect_left(s["days"], h[-1])
                if 0 <= i < j < len(s["days"]):
                    rises.append((s["c"][j] / s["c"][i] - 1, s["symbol"], group is big, any_market, mine))
            bought = [t for t in res.trades if t.symbol in group and (index[t.opened] >= mid) == bool(n)]
            say(f"half {n + 1} {name}: {len(group)} stocks, average {_mean([r[0] * 100 for r in rises if r[1] in group])}%, evenings at a 20-day high {at_high}, of them strongest 20% {strong}, "
                f"and on volume {volume}, calls {calls}, with the Nifty rising {allowed}, bought {len(bought)}, won {sum(gain(t) > 0 for t in bought)}, made Rs {sum(gain(t) for t in bought):.0f}")
        for r, sym, _, any_market, mine in sorted((r for r in rises if r[2]), reverse=True)[:12]:
            got = [t for t in res.trades if t.symbol == sym and (index[t.opened] >= mid) == bool(n)]
            say(f"half {n + 1} riser {sym} {r * 100:+.0f}%: calls {any_market}, with the Nifty rising {mine}, bought {len(got)}, made Rs {sum(gain(t) for t in got):.0f}")

    def show(label: str, values: list[float], trades: int | None = None) -> None:
        say(f"{label}: {(values[-1] / AMOUNT - 1) * 100:+.1f}% ({(values[mid - 1] / AMOUNT - 1) * 100:+.1f} / {(values[-1] / values[mid - 1] - 1) * 100:+.1f}), fall {max_drawdown_pct([AMOUNT, *values])}%" + (f", {trades} trades" if trades is not None else ""))

    values = lambda r: [v for _, v in r.curve]
    show("live", values(res), len(res.trades))
    # strength measured among the large companies alone
    top = [s for s in stocks if s["symbol"] in hundred]
    moves: dict[str, dict[str, float]] = {}
    for s in top:
        for i in range(63, len(s["c"])):
            moves.setdefault(s["days"][i], {})[s["symbol"]] = s["c"][i] / s["c"][i - 63]
    place = {d: {k: sum(v > x for x in row.values()) / len(row) for k, v in row.items()} for d, row in moves.items()}
    wide = views_of(top, BY_KEY["wide." + rule.key.split(".", 1)[1]], days[0], market)
    among = [{**v, "signals": {d: [*x[:6], place[d][v["symbol"]]] for d, x in v["signals"].items() if place.get(d, {}).get(v["symbol"], 0) >= LEAD_RS}} for v in wide]
    on_volume = [{**v, "signals": {d: x for d, x in v["signals"].items() if v["signs"][bisect_left(v["days"], d)] & BIT["volume"]}} for v in among]
    half = AMOUNT / 2
    first = values(sim(views, rule, half))
    for label, group, r in (("Nifty 100, strongest 20% among themselves", among, rule), ("the same, on volume", on_volume, rule),
                            *((f"Nifty 100, {k}", views_of(top, BY_KEY[k], days[0], market), BY_KEY[k]) for k in LARGE_TRIED)):
        alone = sim(group, r)
        show(label, values(alone), len(alone.trades))
        show(f"half live, half {label}", [a + b for a, b in zip(first, values(sim(group, r, half)))])
    # money not in stocks kept in a Nifty 50 fund, always or only while the Nifty is above its 50-day average
    stock_money = [0.0] * len(days)
    by = {s["symbol"]: s for s in stocks}
    for t in res.trades:
        s, sold, n = by[t.symbol], Counter(), t.shares
        for x in t.exits:
            sold[x["date"]] += x["shares"]
        for d in days[index[t.opened]:(index[t.closed] if t.closed else len(days))]:
            n -= sold[d]
            if n and (i := bisect_right(s["days"], d) - 1) >= 0:
                stock_money[index[d]] += n * s["c"][i]
    curve, known = values(res), sorted(nifty)
    close = [nifty[known[max(0, bisect_right(known, d) - 1)]] for d in days]
    for label, inside in (("live, idle cash always in a Nifty 50 fund", lambda d: True), ("live, idle cash in it while the Nifty is above its 50-day average", lambda d: bool(market.get(d, 0) & BIT["nifty50"]))):
        value, before, out_values = curve[0], 0.0, [curve[0]]
        for i in range(1, len(days)):
            fund = max(0.0, 1 - stock_money[i - 1] / curve[i - 1]) if inside(days[i - 1]) else 0.0
            value *= curve[i] / curve[i - 1] + fund * (close[i] / close[i - 1] - 1) - abs(fund - before) * SLIPPAGE_PCT / 100
            before = fund
            out_values.append(value)
        show(label, out_values)


def _money(out: Lab, stocks: list[dict], days: list[str], p: RiskParams, market: dict[str, int]) -> None:
    bullish = {d: m & BULLISH == BULLISH for d, m in market.items() if m & WEEK}
    for key in WATCHED:
        rule = BY_KEY[key]
        views = views_of(stocks, rule, days[0], market)
        run = lambda amount, extra=None: simulate(views, days, amount, p, rule.min_rr, rule.exit, SLIPPAGE_PCT, rule.slots, extra)
        by_amount = {a: run(a) for a in AMOUNTS}
        base, more = by_amount[AMOUNT], run(AMOUNT, (EXTRA, bullish))
        year = len(days) / 250
        profit, before, value, unit, units, added, held, times = base.curve[-1][1] - AMOUNT, AMOUNT, 0.0, 1.0, [1.0], 0.0, 0.0, 0
        for d, value in more.curve:
            held += added
            unit *= value / before  # the day's rise or fall, whatever was paid in before
            units.append(unit)
            pay = more.flows.get(d, 0.0)
            times += pay > 0 and added == 0
            added, before = added + pay, value + pay
        extra = value - AMOUNT - (sum(more.flows.values()) - more.flows.get(days[-1], 0.0)) - profit
        out.money.append(MoneyRow(
            key=key, label=rule.label, returns=[round((r.curve[-1][1] / a - 1) * 100, 1) for a, r in by_amount.items()],
            base_profit=round(profit), base_year_pct=round(profit / AMOUNT / year * 100, 1), base_drawdown_pct=max_drawdown_pct([AMOUNT, *(v for _, v in base.curve)]),
            times=times, in_pct=round(held / EXTRA / len(days) * 100, 0), extra_profit=round(extra),
            extra_year_pct=round(extra / (held / 250) * 100, 1) if held else None, drawdown_pct=max_drawdown_pct(units)))


def _losses(out: Lab, stocks: list[dict], days: list[str], p: RiskParams, market: dict[str, int]) -> None:
    by = {s["symbol"]: s for s in stocks}
    for r in out.ideas:
        rule = BY_KEY[r.key]
        res = simulate(views_of(stocks, rule, days[0], market), days, AMOUNT, p, rule.min_rr, rule.exit, SLIPPAGE_PCT, rule.slots)
        lost = [t for t in res.trades if t.closed and t.gross(0) - t.charges.total <= 0]
        if not lost:
            continue
        up = later = 0
        for t in lost:
            s = by[t.symbol]
            a, b = bisect_left(s["days"], t.opened), bisect_left(s["days"], t.closed)
            if max(s["h"][a:b], default=0.0) >= 2 * t.entry - t.stop0:
                up += 1
            elif max(s["h"][b + 1:b + 1 + AFTER], default=0.0) >= 1.1 * t.entry:
                later += 1
        n, mean = len(lost), lambda xs: round(sum(xs) / len(xs), 1)
        out.losses.append(LossRow(key=r.key, label=r.label, losers=n, was_up_pct=round(up / n * 100, 0), rose_later_pct=round(later / n * 100, 0),
                                  fell_pct=round((n - up - later) / n * 100, 0), stop_pct=mean([(1 - t.stop0 / t.entry) * 100 for t in lost]),
                                  lost_pct=mean([(t.charges.total - t.gross(0)) / (t.shares * t.entry) * 100 for t in lost])))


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


def _prints(out: Lab, stocks: list[dict], days: list[str], found: list[tuple[dict, rallies.Rally]]) -> None:
    middle = days[len(days) // 2]
    seen: Counter = Counter()
    known: Counter = Counter()
    rose: Counter = Counter()
    for s in stocks:
        for i, d in enumerate(s["days"]):
            bits = s["prints"][i]
            if not bits & footprints.QUIET or not s["signs"][i] & KNOWN or not days[0] <= d <= days[-1]:
                continue
            seen[bits] += 1
            up = ahead(s["h"], s["l"], s["c"], i)
            if up is not None:
                known[bits, d >= middle] += 1
                rose[bits, d >= middle] += up
    before: Counter = Counter()  # the quiet evenings from BEFORE sessions before the low until it closed 5% above it
    for s, x in found:
        start = next((i for i in range(x.lo, x.hi + 1) if s["c"][i] >= x.low * STARTED), x.lo)
        for i in range(max(0, x.lo - BEFORE), start + 1):
            if s["prints"][i] & footprints.QUIET and s["signs"][i] & KNOWN:
                before[s["prints"][i]] += 1
    total, starts = sum(seen.values()), sum(before.values())
    out.prints_up_pct = _pct(sum(rose.values()), sum(known.values()))

    def row(mask: int, label: str) -> tuple[SignRow, int]:
        n = [sum(c for (b, h), c in known.items() if h == half and b & mask == mask) for half in (False, True)]
        r = [sum(c for (b, h), c in rose.items() if h == half and b & mask == mask) for half in (False, True)]
        part = lambda xs, whole: _pct(sum(c for b, c in xs.items() if b & mask == mask), whole) or 0.0
        return SignRow(label=label, rallies_pct=part(before, starts), all_pct=part(seen, total), up_pct=_pct(sum(r), sum(n)),
                       first_half_pct=_pct(r[0], n[0]), second_half_pct=_pct(r[1], n[1])), min(n)

    out.prints = sorted((row(footprints.BIT[k], label)[0] for k, label in footprints.PRINTS), key=lambda x: -(x.up_pct or 0))
    groups = []
    for size in (2, 3):
        for picked in combinations(footprints.PRINTS, size):
            x, least = row(sum(footprints.BIT[k] for k, _ in picked), " + ".join(label.split(":")[0] for _, label in picked))
            if least >= MIN_DAYS:
                groups.append(x)
    out.print_groups = sorted(groups, key=lambda x: -(x.first_half_pct or 0))[:GROUPS]


def _bottoms(out: Lab, stocks: list[dict], days: list[str], market: dict[str, int]) -> None:
    middle = days[len(days) // 2]
    for e in ENTRIES:
        cases = []  # (second half, Nifty turned up, above the low, held, late, left)
        for s in stocks:
            for d, sig in s["strong"].get(e, {}).items():
                if not days[0] <= d <= days[-1]:
                    continue
                i, low = bisect_left(s["days"], d), sig[2] / UNDER
                end = next((j for j in range(i + 1, len(s["c"])) if s["l"][j] < low), None)
                top = max(s["h"][i + 1:min(end or len(s["c"]), i + 1 + FOLLOW)], default=0.0)
                held = True if top >= low * REBOUND else False if end else None
                late = ((sig[1] - low) / (top - low) * 100, (top / sig[1] - 1) * 100) if held else (None, None)
                cases.append((d >= middle, bool(market.get(d, 0) & BIT["nifty20"]), (sig[1] / low - 1) * 100, held, *late))
        if not cases:
            continue
        known = [x for x in cases if x[3] is not None]
        chance = lambda xs: _pct(sum(x[3] for x in xs), len(xs))
        good = [x for x in known if x[3]]
        mean = lambda n: round(sum(x[n] for x in good) / len(good), 1) if good else None
        timed = [x for x in known if x[1]]
        out.bottoms.append(BottomRow(key=e, cases=len(cases), above_pct=round(sum(x[2] for x in cases) / len(cases), 1), held_pct=chance(known),
                                     needs_pct=round(sum((100 + x[2] - 100 * UNDER) / (100 * REBOUND - 100 * UNDER) for x in cases) / len(cases) * 100, 1),
                                     first_half_pct=chance([x for x in known if not x[0]]), second_half_pct=chance([x for x in known if x[0]]),
                                     timed_pct=chance(timed), timed_cases=len(timed), late_pct=mean(4), left_pct=mean(5)))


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


