"""The live breakout rules give the same buys, share counts and sales as the test (backtest/), and the evening job acts on them."""
import random
from datetime import date, datetime, time, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.backtest import signals, strong
from app.backtest.exits import AVERAGE
from app.backtest.report import views_of
from app.backtest.rules import BY_KEY
from app.backtest.simulate import simulate
from app.backtest.store import BundleStore
from app.calls import breakout
from app.broker.base import Holding
from app.calls.desk import TradeDesk
from app.calls.sizing import KiteBalance
from app.cloud.candles import MemoryCandleStore
from app.cloud.store import MemoryStore
from app.config import settings
from app.core.models import Candle, Side
from app.jobs.evening import EveningJob, Sources
from app.data import nse_eod
from app.report.report import NIFTY
from app.risk.gate import RiskGate
from app.risk.rules import RiskParams
from tests.test_backtest import weekdays
from tests.test_desk import _Feed, _Kite, Fill

IST = timezone(timedelta(hours=5, minutes=30))
DAYS = weekdays(400)
RULE = BY_KEY["lead.weak50.nifty50"]


def candle(d: date, o: float, h: float, lo: float, c: float, v: float) -> Candle:
    return Candle(ts=datetime.combine(d, time(9, 15), IST), open=round(o, 2), high=round(h, 2), low=round(lo, 2), close=round(c, 2), volume=int(v))


def market(seed: int = 3, n: int = 40):
    """Made-up stocks in 4 sectors and a Nifty 50 that rises, falls for a while and rises again."""
    rnd, stocks, level, nifty = random.Random(seed), {}, 20_000.0, {}
    moves = [rnd.gauss(0.0012 if i < 220 or i > 270 else -0.004, 0.006) for i in range(len(DAYS))]
    for d, m in zip(DAYS, moves):
        level *= 1 + m
        nifty[d.isoformat()] = round(level, 2)
    for k in range(n):
        p, drift, out = 500.0, rnd.gauss(0.0004, 0.002), []
        for d, m in zip(DAYS, moves):
            o = p * (1 + rnd.gauss(0, 0.003))
            p = o * (1 + m + drift + rnd.gauss(0, 0.013))
            out.append(candle(d, o, max(o, p) * (1 + rnd.random() * 0.004), min(o, p) * (1 - rnd.random() * 0.004), p, rnd.lognormvariate(14, 0.5)))
        stocks[f"I{k}"] = out
    return stocks, nifty, {k: f"Sector {int(k[1:]) % 4}" for k in stocks}


@pytest.fixture(scope="module")
def world():
    """The market as the backtest job stores it: whole history, every day's filter, all at once."""
    candles, nifty, sectors = market()
    stocks = {}
    for k, bars in candles.items():
        e = signals.blank(f"S{k[1:]}")
        e.update(days=[d.isoformat() for d in DAYS], o=[c.open for c in bars], h=[c.high for c in bars], l=[c.low for c in bars], c=[c.close for c in bars],
                 v=[c.volume for c in bars], thin=[d.isoformat() for t, d in enumerate(DAYS) if not signals.tradable(bars, t)])
        stocks[k] = e
    signs = strong.enrich(stocks, nifty, sectors)
    return candles, nifty, sectors, stocks, signs


def read(world, t: int) -> dict:
    """The live evening of DAYS[t]: only the candles known then."""
    candles, nifty, sectors = world[:3]
    day = DAYS[t].isoformat()
    return breakout.read_market({k: breakout.entry(f"S{k[1:]}", c[:t + 1]) for k, c in candles.items()}, {d: v for d, v in nifty.items() if d <= day}, sectors, day)


def test_live_buys_are_the_buys_of_the_test(world):
    stocks, signs = world[3:]
    views = views_of(list(stocks.values()), RULE, "", signs)
    held_back = checked = 0
    evenings = sorted({d for v in views for d in v["signals"]} | {d for s in stocks.values() for d in s["strong"]["lead"]})
    for d in random.Random(1).sample(evenings, 25) + [DAYS[-1].isoformat()]:
        t = DAYS.index(date.fromisoformat(d))
        want = {v["symbol"]: v["signals"][d] for v in views if d in v["signals"]}
        got = read(world, t)
        buys = {sym: r["buy"] for sym, r in got["rows"].items() if r.get("buy")}
        assert buys.keys() == want.keys()
        for sym, b in buys.items():
            _, price, stop, _, final, day, _ = want[sym]
            assert (b["price"], b["stop"], b["final"], b["day"]) == (price, stop, final, day)
            assert got["rows"][sym]["passed"] == breakout.CHECKS and got["rows"][sym]["list"] == "opportunity"
        assert sorted(buys, key=lambda s: buys[s]["rank"]) == sorted(want, key=lambda s: (-want[s][6], s))
        # a row has every check exactly when it is a buy, and with the Nifty 50 weak a breakout waits on Radar
        assert {s for s, r in got["rows"].items() if r["passed"] == breakout.CHECKS} == buys.keys()
        leads = {s["symbol"] for s in stocks.values() if d in s["strong"]["lead"]}
        assert all(got["rows"][s]["list"] == "radar" and "Nifty 50 is under" in got["rows"][s]["reason"] for s in leads - buys.keys())
        for k, s in stocks.items():
            assert got["against"][s["symbol"]][d] == s["against"][t]
        held_back, checked = held_back + len(leads - buys.keys()), checked + len(buys)
    assert held_back and checked > 10


@pytest.mark.parametrize("exit", ["weak50", "alone50", "avg50"])
def test_live_sales_are_the_sales_of_the_test(world, exit):
    candles, _, _, stocks, signs = world
    rule = BY_KEY[f"lead.{exit}.nifty50"]
    views = views_of(list(stocks.values()), rule, "", signs)
    days = [d.isoformat() for d in DAYS]
    r = simulate(views, days[80:], 10_000_000, RiskParams(max_new_trades_day=0, weekly_limit_r=50), rule.min_rr, rule.exit)
    kinds = set()
    for t in r.trades:
        k = next(k for k, s in stocks.items() if s["symbol"] == t.symbol)
        against = dict(zip(days, stocks[k]["against"]))
        plan = breakout.plan_of(t.symbol, {"rule": rule.key, "exit_rule": exit, "buy": {"price": t.entry, "stop": t.stop0, "final": t.entry * 2}})
        ask = lambda upto: breakout.manage(plan, candles[k][:upto + 1], date.fromisoformat(t.opened), t.shares, t.shares, t.entry, 0, against)
        last = days.index(t.closed) if t.closed else len(days) - 1
        decided = last - (t.reason == "average")  # sold at the open after the evening it was decided
        for i in range(days.index(t.opened), decided):
            assert ask(i).action == "hold", (t.symbol, days[i])
        c = ask(decided)
        if t.closed is None:
            assert c.action == "hold" or c.headline.endswith("at the next open")
            continue
        assert c.action == "exit" and c.exit_reason == t.reason and c.stop == t.stop0
        assert ask(len(days) - 1).exit_reason == t.reason  # it stands until the shares are sold
        kinds.add(t.reason)
    assert kinds == {"stop", "average"} and len(r.trades) > 20


def rows_of(calls: list[tuple]) -> list[dict]:
    return [{"symbol": s, "buy": {"rank": n, "price": p, "stop": x, "final": p + 10 * (p - x), "highest": p + 8 / 3 * (p - x), "t1": None, "day": "2026-12-23"}}
            for n, (s, p, x) in enumerate(calls, 1)]


EVENING, OPEN = datetime(2026, 12, 23, 18, 40, tzinfo=IST), datetime(2026, 12, 24, 9, 16, tzinfo=IST)


def test_live_share_counts_are_the_share_counts_of_the_test():
    rnd = random.Random(5)
    for _ in range(40):
        amount, stocks, calls, opens = rnd.uniform(40_000, 300_000), [], [], {}
        for k in range(6):
            p = round(rnd.uniform(100, 3000), 2)
            x, o = round(p * (1 - rnd.uniform(0.02, 0.12)), 2), round(p * (1 + rnd.gauss(0, 0.03)), 2)
            sym, final = f"S{k}", p + 10 * (p - x)
            calls.append((sym, p, x))
            opens[sym] = o
            stocks.append({"symbol": sym, "days": ["2026-12-23", "2026-12-24"], "o": [p, o], "h": [p, max(o, p)], "l": [p, x + 0.01 if o > x else o], "c": [p, o],
                           "against": [0, 0], "events": {}, "signals": {"2026-12-23": ["buy", p, x, None, final, "2026-12-23", 1 - k / 10]}})
        r = simulate(stocks, ["2026-12-24"], amount, exit="weak50")
        want = {t.symbol: t.shares for t in r.trades}
        got = breakout.plan_orders(rows_of(calls), RiskGate(None), KiteBalance(amount, amount), OPEN, opens)
        # cash is reserved the evening before in the test, so a gap can free a little more here: compare what both can buy
        mine = {o.symbol: o.shares for o in got if o.state == "buy"}
        first = next(iter(want), None)
        assert len(want) <= 3 and (first is None or mine[first] == want[first])
        for sym in want.keys() & mine.keys():
            assert mine[sym] == want[sym] or r.no_money


def test_orders_follow_the_account_rules():
    calls = rows_of([("A", 500, 480), ("B", 1000, 960), ("C", 200, 190), ("D", 300, 290)])
    g = RiskGate(None)
    plan = lambda bal=KiteBalance(100_000, 100_000), now=EVENING, **kw: {o.symbol: o for o in breakout.plan_orders(calls, g, bal, now, **kw)}
    got = plan()
    # 0.5% of 1,00,000 = 500: 25 x 500, 12 x 1,000, 50 x 200; the 4th waits, 3 new trades a day is the limit
    assert [(o.state, o.shares) for o in got.values()] == [("buy", 25), ("buy", 12), ("buy", 50), ("spare", 50)]
    assert got["A"].amount == 12_500 and got["A"].risk == 500 and got["A"].session == "2026-12-24"
    assert [o.state for o in plan(KiteBalance(100_000, 14_000)).values()] == ["buy", "no_money", "no_money", "no_money"]  # what is left buys under half
    assert plan(None)["A"].state == "login" and plan(None)["A"].shares is None
    assert plan(KiteBalance(100_000, 100_000, {"A"}))["A"].state == "held" and plan(KiteBalance(100_000, 100_000, {"A"}))["D"].state == "buy"
    # a higher open buys fewer, a much higher one or one at the stop nothing; after the session it is over
    live = plan(now=OPEN, live={"A": 505.0, "B": 1200.0, "C": 190.0})
    assert live["A"].shares == 20 and [live[s].state for s in "BCD"] == ["skip", "skip", "buy"]
    assert plan(now=datetime(2026, 12, 24, 15, 31, tzinfo=IST))["A"].state == "over"
    # today's loss limit doesn't stop tomorrow's buy, the weekly one does
    g.clock = lambda: EVENING
    g.limits.record(EVENING, -3.0)
    assert plan()["A"].state == "buy"
    g.limits.record(EVENING, -3.0)
    assert plan()["A"].state == "blocked" and "Weekly" in plan()["A"].why
    assert g.clock() == EVENING and g.params.max_new_trades_day == 3  # left as they were


def test_a_buy_on_a_call_gets_its_plan_and_is_sold_by_the_rule(world):
    candles, _, _, stocks, signs = world
    views = views_of(list(stocks.values()), RULE, "", signs)
    days = [d.isoformat() for d in DAYS]
    r = simulate(views, days[80:], 10_000_000, RiskParams(max_new_trades_day=0, weekly_limit_r=50), RULE.min_rr, RULE.exit)
    t = next(t for t in r.trades if t.reason == "average")
    k, a, z = next(k for k, s in stocks.items() if s["symbol"] == t.symbol), days.index(t.opened), days.index(t.closed)
    sig = stocks[k]["strong"]["lead"][days[a - 1]]
    store, kite, seen = MemoryStore(), _Kite(), [a]
    store.add_call({"symbol": t.symbol, "kind": "entry", "model": "breakout", "as_of": days[a - 1], "rule": RULE.key, "exit_rule": "weak50",
                    "buy": {"price": sig[1], "stop": sig[2], "final": sig[4]}})

    class Chart:
        interval = "1d"

        def __init__(self, bars):
            self.candles = bars
    kite.holdings = lambda: []
    opened = datetime.combine(DAYS[a], time(9, 15, 20), IST)
    gate = RiskGate(_Feed(), clock=lambda: opened)
    # the exit rule in the settings changes later: this trade keeps the one it was bought with
    d = TradeDesk(kite, gate, lambda s: Chart(candles[k][:seen[0]]), store, lambda s: dict(zip(days, stocks[k]["against"])))
    kite.fills.append(Fill(trade_id="b1", order_id="o1", symbol=t.symbol, side=Side.BUY, quantity=5, price=t.entry, filled_at=opened))
    ci = d.sync().booked[0]
    plan = gate.plans[ci.plan_id]
    assert plan.stop == sig[2] and plan.exit_rule == "weak50" and not gate.records[ci.plan_id].refusals
    assert d.calls()[0].headline.startswith("Hold") and "Bought today" in d.calls()[0].detail  # before the evening's candle is stored
    seen[0] = z
    c = d.breakout_calls()[0]
    assert c.headline == "Sell all 5 shares at the next open" and c.target is None and c.t1 is None and c.rule == "breakout"
    kite.fills.append(Fill(trade_id="s1", order_id="o2", symbol=t.symbol, side=Side.SELL, quantity=5, price=candles[k][z].open, filled_at=opened + timedelta(days=30)))
    d.sync()
    assert gate.journal[-1].exit_reason == "average" and not gate.journal[-1].warnings


def test_a_buy_on_a_day_without_a_kite_login_still_gets_the_plan_of_its_call():
    call = {"symbol": "A", "kind": "entry", "model": "breakout", "as_of": "2026-12-01", "rule": RULE.key, "exit_rule": "weak50",
            "buy": {"price": 500, "stop": 480, "final": 700, "highest": 553}}
    bars = [candle(d, 505, 510, 500, 505, 1) for d in weekdays(80)]

    class Chart:
        interval, candles, external = "1d", bars, SimpleNamespace(swings=[])
    for avg, ours in ((503.0, True), (300.0, False)):  # bought at 300: long before the call, so not on it
        store, kite = MemoryStore(), _Kite()
        store.add_call(call)
        kite.holdings = lambda: [Holding(symbol="A", quantity=10, average_price=avg, last_price=505, pnl=0)]
        d = TradeDesk(kite, RiskGate(_Feed()), lambda s: Chart(), store, lambda s: {})
        d.sync()
        plan = d.gate.open_plan_for("A")
        assert (plan is not None and plan.entry_model == "breakout" and plan.stop == 480) == ours
        d.sync()
        assert d.gate.held("A") == (10 if ours else 0)  # booked once


def test_which_call_a_buy_belongs_to():
    c = lambda day, sym="A", model="breakout": {"symbol": sym, "model": model, "as_of": day}
    calls = [c("2026-12-23"), c("2026-12-21"), c("2026-12-01")]
    pick = lambda d, sym="A": breakout.call_for_buy(calls, sym, date.fromisoformat(d))
    assert pick("2026-12-24") is calls[0] and pick("2026-12-23") is calls[1]  # a call is for the days after its evening
    assert pick("2026-12-28") is calls[0]  # over Christmas and the weekend
    assert pick("2026-12-14") is None and pick("2026-12-24", "B") is None
    assert breakout.call_for_buy([c("2026-12-23", model=None)], "A", date(2026, 12, 24)) is None  # an old 7-step call


def test_missing_prices_stop_buys_and_the_sell_rule_waits(world):
    candles, nifty, sectors, stocks, signs = world
    views = views_of(list(stocks.values()), RULE, "", signs)
    d = max(d for v in views for d in v["signals"])
    t = DAYS.index(date.fromisoformat(d))
    known = {x: v for x, v in nifty.items() if x < d}
    entries = lambda cut=0: {k: breakout.entry(f"S{k[1:]}", c[:t + (0 if int(k[1:]) < cut else 1)]) for k, c in candles.items()}
    late = breakout.read_market(entries(), known, sectors, d)
    assert "Nifty 50 close is missing" in late["note"] and not any(r.get("buy") for r in late["rows"].values())
    few = breakout.read_market(entries(10), {**known, d: nifty[d]}, sectors, d)
    assert few["note"].startswith("Only 30 of 40") and not any(r.get("buy") for r in few["rows"].values())
    assert all(d not in x for x in few["against"].values()) and all(d not in x for x in late["against"].values())
    # a stock never bought: trade-to-trade or under surveillance
    sym = next(v["symbol"] for v in views if d in v["signals"])
    barred = breakout.read_market(entries(), {**known, d: nifty[d]}, sectors, d, barred={sym})["rows"][sym]
    assert barred["list"] == "universe" and barred["reason"].startswith("Not allowed")
    # an evening already judged stays as it was
    kept = breakout.keep_past({"against": {"S1": {d: 7}, "GONE": {d: 1}}}, {"S1": {d: 0, "2030-01-01": 3}})
    assert kept == {"S1": {d: 7, "2030-01-01": 3}, "GONE": {d: 1}}


def test_the_evening_job_calls_alerts_and_keeps_what_the_sell_rule_needs(world, monkeypatch):
    candles, nifty, sectors, stocks, signs = world
    views = views_of(list(stocks.values()), RULE, "", signs)
    d = max((d for v in views for d in v["signals"]), key=lambda d: (sum(d in v["signals"] for v in views), d))
    today, buys = date.fromisoformat(d), {v["symbol"] for v in views if d in v["signals"]}
    store, saved, bundles = MemoryStore(), MemoryCandleStore(), BundleStore()
    for k, c in candles.items():
        saved.save(k, "1d", [x for x in c if signals.ist_day(x) < today])
    saved.save(NIFTY, "1d", [candle(date.fromisoformat(x), v, v, v, v, 1) for x, v in nifty.items() if x < d])
    for name, value in (("BACKFILL_BELOW", 0), ("HISTORY_TARGET", 0)):
        monkeypatch.setattr(f"app.jobs.evening.{name}", value)

    def none(*a):
        raise nse_eod.NotPublished("none")
    src = Sources(bhavcopy=lambda x: {f"S{k[1:]}": nse_eod.BhavRow(f"S{k[1:]}", k, "EQ", next(c for c in v if signals.ist_day(c) == today), 1e9) for k, v in candles.items()},
                  history=lambda *a: [], index_list=lambda: [{"symbol": f"S{k[1:]}", "isin": k, "name": k, "sector": x} for k, x in sectors.items()],
                  surveillance=set, results=lambda names=None: {}, fo_ban=lambda x: set(), index_close=lambda x: candle(x, *[nifty[d]] * 4, 1),
                  kite_master=dict, upstox_master=dict)
    now = datetime.combine(today, time(18, 40), IST)
    job = lambda: EveningJob(store, saved, today=today, sources=src, bundles=bundles,
                             orders=lambda rows: breakout.plan_orders(rows, RiskGate(None), KiteBalance(100_000, 100_000), now))
    out = job().run()
    assert out["as_of"] == d and out["counts"]["opportunity"] == len(buys) and out["market"]["rising"]
    assert {c["symbol"] for c in store.calls()} == buys and all(c["model"] == "breakout" and c["exit_rule"] == "weak50" for c in store.calls())
    alerts = [a for a in store.alerts() if a["kind"] == "opportunity"]
    assert 1 <= len(alerts) <= 3 and all(a["title"].startswith("Buy ₹") and "at the market open" in a["body"] for a in alerts)
    assert bundles.load("live")["against"].keys() == {s["symbol"] for s in stocks.values()}
    n = len(store.alerts())
    job().run()  # a retry adds nothing
    assert len(store.alerts()) == n and len(store.calls()) == len(buys)
    # without a Kite login the alert still says what to buy
    store2 = MemoryStore()
    EveningJob(store2, saved, today=today, sources=src).run()
    assert any("Log in to Kite" in a["body"] for a in store2.alerts() if a["kind"] == "opportunity")


def test_the_rules_in_words_use_the_numbers_of_the_code(monkeypatch):
    p = RiskParams()
    text = str(breakout.describe(p))
    for x in ("80%", "last 20 days", "1.5x", "top 30%", "0.5%", "both the Nifty 50 and its sector", "It never moves"):
        assert x in text
    monkeypatch.setattr(settings, "live_rule", "lead.alone50.nifty50")
    assert "only while the Nifty 50 is above its own" in str(breakout.describe(p))
    for bad in ("wide.weak50.nifty50", "lead.atr3.nifty50", "nonsense"):
        monkeypatch.setattr(settings, "live_rule", bad)
        with pytest.raises(ValueError):
            breakout.live_rule()
    assert set(AVERAGE) >= {"weak50", "alone50", "avg50"}
