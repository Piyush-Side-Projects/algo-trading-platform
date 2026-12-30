"""The day price: a limit under the last close for one session, else a buy near that day's close. No buy is lost."""
from datetime import date, datetime, time

import pytest

from app import lambda_handler
from app.broker.base import BrokerOrder
from app.calls.breakout import next_session
from app.calls.sizing import KiteBalance, read_balance
from app.cloud.store import MemoryStore
from app.core.models import Side
from app.growth import book
from app.picks import company, exits, orders, rules, timing
from app.picks.announce import announce, closing
from app.report.report import judge_call
from app.risk.gate import RiskGate
from tests.test_desk import _Kite
from tests.test_picks import EVENING, IST, STRONG, TODAY, answered, bars, place, row

NEXT = next_session(TODAY)
at = lambda h, m: datetime.combine(NEXT, time(h, m), IST)
planned = lambda rows, now=EVENING, live=None, bal=KiteBalance(1e6, 1e6), store=None: orders.plan(rows, RiskGate(None), bal, now, company.account(store or MemoryStore(), 1e6, TODAY), live)


def after(n: int) -> list[date]:
    out = [next_session(TODAY)]
    while len(out) < n:
        out.append(next_session(out[-1]))
    return out


def test_the_price_is_three_quarters_of_a_days_move_under_the_close():
    c = bars([100.0] * 20)  # each day moves 1%
    assert timing.move(c) == pytest.approx(0.01) and timing.move(c[:14]) is None
    assert timing.ask(3924.8, 0.0376324908) == 3814.0  # SHAILY, 29 Dec 2026
    # NSE takes prices in steps, wider for a higher price; never above the rule's own price
    assert [timing.ask(x, 0.04) for x in (100.03, 700.0, 3001.0, 7001.0, 15001.0, 30001.0)] == [97.02, 679.0, 2910.9, 6790.5, 14550.0, 29100.0]


def test_every_stock_that_passes_gets_a_price_for_one_day():
    r = place(answered())
    assert r["list"] == "opportunity" and r["buy"] == {"kind": "limit", "price": timing.ask(r["close"], r["pick"]["move"]), "session": NEXT.isoformat()}
    assert r["buy"]["price"] < r["close"] and "near the close" in r["reason"]
    assert place(answered(), row(news=("2026-12-22", "It won an order")))["buy"] == r["buy"]  # news decides nothing
    assert place(answered(filed=None))["buy"] is None  # an open check: no price at all
    before = row()  # a scan from before the day price
    before["pick"]["pace"] = {"move": before["pick"].pop("move")}
    assert place(answered(), {**before, "wait": {"price": 1.0, "since": "2026-12-01", "until": "2026-12-30"}})["buy"] == r["buy"]
    del before["pick"]["pace"]
    assert place(answered(), before)["list"] == "radar"


def test_the_limit_stands_until_310_then_it_is_a_buy_near_the_close():
    r = place(answered())
    ask, up = r["buy"]["price"], r["close"] * 1.08
    get = lambda now, live=None: planned([r], now, {"AAA": live} if live else None)[0]
    for o in (get(EVENING), get(at(11, 0), up), get(at(15, 9), up)):  # the price ran away: still the same order
        assert (o.state, o.ask, o.closing, o.price, o.highest, o.stop) == ("buy", True, False, ask, ask, exits.stop_for(ask))
    o = get(at(15, 10), up)
    assert (o.state, o.closing, o.price, o.highest) == ("buy", True, up, up) and o.shares == int(50_000 / up)
    assert get(at(15, 31), up).state == "over"


def test_the_evening_alert_and_the_reminder():
    store, r = answered(), place(answered())
    announce(store, [r], TODAY.isoformat(), planned)
    said = lambda: [a for a in store.alerts() if a["kind"] == "opportunity"]
    assert len(said()) == 1 and said()[0]["title"].startswith(f"Buy AAA at ₹{r['buy']['price']:,.2f} on 24 Dec: ") and "3:10 PM" in said()[0]["body"]
    assert store.calls()[0]["ask"] and exits.call_for_buy(store.calls(), "AAA", NEXT)
    assert closing(store, planned([r], at(15, 5))) == 0
    two = [r, {**place(answered(), row("BBB")), "list": "opportunity", "buy": r["buy"], "theme": "x"}]
    assert closing(store, planned(two, at(15, 10))) == 2 and closing(store, planned(two, at(15, 15))) == 0  # once a day
    assert said()[0]["title"] == "Buy near the close: AAA, BBB" and "market order" in said()[0]["body"]
    # one that was filled, or that the account has no place for, is not in it
    assert closing(MemoryStore(), planned([r], at(15, 10), bal=KiteBalance(1e6, 1e6, {"AAA"}))) == 0
    assert closing(MemoryStore(), planned([r], at(15, 10), bal=None)) == 1  # no Kite login: said without a count


def test_the_market_job_sends_the_reminder(monkeypatch):
    store = answered()
    store.save_scan(TODAY.isoformat(), [row()], {})
    seen = {}
    monkeypatch.setattr(lambda_handler, "_orders", lambda rows, live=None: seen.update(live=live) or planned(rows, seen["now"], live))
    monkeypatch.setattr("app.api.cloud_routes.quotes", lambda symbols, s: {"quotes": [{"symbol": "AAA", "ltp": 800.0}]})
    run = lambda now: seen.update(now=now) or lambda_handler._closing(store, now)
    assert run(at(15, 5)) == 0 and run(at(15, 30)) == 0 and not store.alerts()
    assert run(at(15, 10)) == 1 and seen["live"] == {"AAA": 800.0} and run(at(15, 15)) == 0
    # without live prices it still goes out; an older scan says nothing about today
    monkeypatch.setattr("app.api.cloud_routes.quotes", lambda symbols, s: 1 / 0)
    store.items = {k: v for k, v in store.items.items() if not k[0].startswith("ONCE")}
    assert run(at(15, 20)) == 1
    later = datetime.combine(next_session(NEXT), time(15, 10), IST)
    assert run(later) == 0


def test_an_open_order_does_not_use_up_its_own_money():
    class Kite(_Kite):
        def orders(self):
            o = dict(order_id="1", symbol="AAA", side=Side.BUY, order_type="LIMIT", product="CNC", quantity=60, filled_quantity=10, price=700.0, status="OPEN")
            return [BrokerOrder(**o), BrokerOrder(**{**o, "symbol": "BBB", "status": "CANCELLED"})]
    bal = read_balance(Kite())
    assert bal.ordered == {"AAA": 35_000.0} and bal.equity == 1_000_000 + 35_000
    r = place(answered())
    low = KiteBalance(1e6, 0.0, set(), {"AAA": 50_000.0})
    assert planned([r], bal=low)[0].state == "buy" and planned([r], bal=KiteBalance(1e6, 0.0))[0].state == "no_money"


def test_nearest_its_average_first_and_the_trades_of_a_day_are_counted():
    near, far = {**row("NEAR"), "theme": "a"}, {**row("FAR"), "theme": "b"}
    far["pick"] = {**far["pick"], "over": near["pick"]["over"] + 0.05}
    more = [{**row(f"W{i}"), "theme": f"w{i}", "pick": {**far["pick"], "over": 0.5}} for i in range(2)]
    out = rules.sort_out([far, near, *more], _All(answered()))
    assert [r["symbol"] for r in out][:2] == ["NEAR", "FAR"]
    assert [o.state for o in planned(out)] == ["buy"] * 3 + ["spare"]  # 3 new trades a day in Settings


class _All(company.Answers):
    """Every stock answered like AAA."""
    def checks(self, symbol):
        return super().checks("AAA")


def test_the_report_scores_it_from_the_price_it_was_bought_at():
    call = {"symbol": "A", "as_of": TODAY.isoformat(), "entry": 95.0, "stop": 76.0, "t1": 133.0, "ask": True}
    assert judge_call(call, bars([100.0], [TODAY])).outcome == "open"
    assert judge_call(call, bars([94.0, 134.0], after(2))).outcome == "hit"
    late = judge_call(call, bars([100.0, 134.0], after(2)))  # not reached: bought at that day's close, its stop and target move with it
    assert (late.outcome, late.entry, late.stop, late.target) == ("open", 100.0, 80.0, 140.0)
    assert judge_call(call, bars([100.0, 141.0], after(2))).outcome == "hit" and judge_call(call, bars([100.0, 79.0], after(2))).outcome == "miss"
    old = {**call, "ask": None, "until": after(20)[-1].isoformat()}  # a 20-session order of the older rule
    assert judge_call(old, bars([140.0] * 5, after(5))).outcome == "open" and judge_call(old, bars([100.0, 94.0, 140.0], after(3))).outcome == "hit"


def test_the_20_session_orders_are_called_off_once():
    store = answered()
    book.save(store, company.STATE, timing.WAITS, {"waits": {k: {"price": 700.0, "since": "2026-12-28", "until": "2027-01-25"} for k in ("AAA", "BBB", "HELD")}})
    r = place(store)
    for _ in range(2):
        announce(store, [r], TODAY.isoformat(), None, {"HELD"})
    off = {a["symbol"]: a for a in store.alerts() if a["title"].startswith("Cancel")}
    assert set(off) == {"AAA", "BBB"} and len(store.alerts()) == 3
    assert f"₹{r['buy']['price']:,.2f}" in off["AAA"]["body"] and "no buy tonight" in off["BBB"]["body"]