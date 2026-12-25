"""Buy at the next open, or ask one lower price first: which, at what price, and how long."""
from datetime import date

import pytest

from app.calls.breakout import next_session
from app.calls.sizing import KiteBalance
from app.cloud.store import MemoryStore
from app.picks import company, exits, orders, rules, timing
from app.picks.announce import announce
from app.report.report import judge_call
from app.risk.gate import RiskGate
from tests.test_picks import EVENING, STRONG, TODAY, answered, bars, place, row

FAST = STRONG[5:] + [STRONG[-1] * x for x in (1.05, 1.1, 1.15, 1.2, 1.25)]


def after(n: int) -> list[date]:
    out = [next_session(TODAY)]
    while len(out) < n:
        out.append(next_session(out[-1]))
    return out


def test_each_sign_has_its_limit():
    calm = {"over": 0.15, "rsi": 69.9, "five": 0.10, "twenty": 0.20, "move": 0.045, "new_high": True, "volume": 1.9}
    assert not any(s["on"] for s in timing.signs(calm))
    fast = {"over": 0.151, "rsi": 70, "five": 0.101, "twenty": 0.201, "move": 0.046, "new_high": True, "volume": 2.0}
    assert all(s["on"] for s in timing.signs(fast))
    assert sum(s["on"] for s in timing.signs({**fast, "new_high": False})) == 5  # volume alone says nothing


def test_the_numbers_behind_the_signs():
    c = bars(STRONG[:-1] + [STRONG[-2] * 1.1])
    p = timing.read(c)
    assert p["five"] == pytest.approx(c[-1].close / c[-6].close - 1, abs=1e-5) and p["new_high"] and p["volume"] == 1
    assert timing.rsi([1.0 + i for i in range(40)]) == 100 and timing.rsi([5.0] * 40) == 50
    assert timing.read(bars([100.0] * 40)) is None


def test_calm_is_bought_at_the_open_and_a_fast_one_gets_a_lower_price():
    calm, fast = place(answered()), place(answered(), row(closes=FAST))
    assert calm["buy"] == {"kind": "open"}
    b = fast["buy"]
    assert fast["list"] == "opportunity" and b["kind"] == "limit" and b["until"] == after(20)[-1].isoformat()
    assert b["price"] == pytest.approx(fast["close"] * (1 - fast["pick"]["pace"]["move"]), abs=0.01) and "ask ₹" in fast["reason"]
    # one more order, news or not: it decides nothing
    assert place(answered(), row(closes=FAST, news=("2026-12-22", "It won an order")))["buy"] == b
    # an open or failed check gives no price at all
    assert place(answered(filed=None), row(closes=FAST))["buy"] is None
    # a scan from before the signs: no guess
    old = row()
    del old["pick"]["pace"]
    assert place(answered(), old)["list"] == "radar"


def test_the_wait_ends_when_it_is_reached_or_after_20_sessions():
    w = {"price": 95.0, "since": TODAY.isoformat(), "until": after(20)[-1].isoformat()}
    flat = lambda n, low=100.0: bars([100.0] * (n - 1) + [low], after(n))
    assert timing.follow(w, bars([100.0], [TODAY])) == w
    assert timing.follow(w, flat(19)) == w
    assert timing.follow(w, flat(20))["due"] and timing.follow(w, flat(21)) is None
    assert timing.follow(w, flat(3, 90.0)) is None
    split = [(after(2)[1].isoformat(), 0.5, 0.5)]
    assert timing.follow(w, bars([50.0] * 5, after(5)), split)["price"] == 47.5


def test_a_waiting_order_stands_through_the_dip_and_turns_into_a_buy():
    w = {"price": 700.0, "since": "2026-12-01", "until": "2026-12-30"}
    dipped = {**row(closes=STRONG[:-1] + [STRONG[-1] * 0.85]), "wait": w}
    r = place(answered(), dipped)
    assert not r["pick"]["strong"] and r["list"] == "opportunity" and r["buy"]["price"] == 700
    due = place(answered(), {**dipped, "wait": {**w, "due": True}})
    assert due["buy"]["kind"] == "open" and "was not reached in 20 sessions" in due["reason"]
    weak = answered(results={k: {"ok": False, "text": "weak"} for k in company.FROM_RESULTS})
    assert place(weak, dipped)["buy"] is None  # the company no longer passes


def test_the_order_and_its_alert():
    store = answered()
    fast = place(store, row(closes=FAST))
    plan = lambda rows, live=None: orders.plan(rows, RiskGate(None), KiteBalance(1e6, 1e6), EVENING, company.account(store, 1e6, TODAY), live)
    o = plan([fast])[0]
    ask = fast["buy"]["price"]
    assert (o.state, o.price, o.highest, o.until) == ("buy", ask, ask, fast["buy"]["until"]) and o.stop == exits.stop_for(ask)
    announce(store, [fast], TODAY.isoformat(), plan)
    said = [a for a in store.alerts() if a["kind"] == "opportunity"]
    assert len(said) == 1 and said[0]["title"].startswith(f"Ask ₹{ask:,.2f} for AAA") and "GTT" in said[0]["body"]
    assert timing.waits(store)["AAA"]["price"] == ask
    # the next evening it is the same order, said once, at the first price
    later = {**row(closes=FAST), "day": after(1)[0].isoformat(), "wait": timing.waits(store)["AAA"]}
    announce(store, [place(store, later)], after(1)[0].isoformat(), plan)
    assert len([a for a in store.alerts() if a["kind"] == "opportunity"]) == 1 and len(store.calls()) == 1
    # bought late in the wait: still a trade of the setup
    call = store.calls()[0]
    assert exits.call_for_buy([call], "AAA", after(15)[-1]) and not exits.call_for_buy([call], "AAA", after(21)[-1])


def test_buys_for_the_open_come_first_and_waiting_orders_use_no_trade_of_the_day():
    s = MemoryStore()
    near, far = {**row("NEAR"), "theme": "a"}, {**row("FAR"), "theme": "b"}
    far["pick"] = {**far["pick"], "over": near["pick"]["over"] + 0.05}
    rows = [far, near, *({**row(f"W{i}", FAST), "theme": f"w{i}"} for i in range(4))]
    out = rules.sort_out(rows, _All(answered()))
    assert [r["symbol"] for r in out][:2] == ["NEAR", "FAR"]
    got = orders.plan(out, RiskGate(None), KiteBalance(1e6, 1e6), EVENING, company.account(s, 1e6, TODAY))
    assert [o.state for o in got] == ["buy"] * 6 and sum(o.until is not None for o in got) == 4


class _All(company.Answers):
    """Every stock answered like AAA."""
    def checks(self, symbol):
        return super().checks("AAA")


def test_the_report_scores_it_from_the_day_it_was_reached():
    call = {"symbol": "A", "as_of": TODAY.isoformat(), "entry": 95.0, "stop": 76.0, "t1": 133.0, "until": after(20)[-1].isoformat()}
    assert judge_call(call, bars([140.0] * 5, after(5))).outcome == "open"  # it ran away: never bought
    assert judge_call(call, bars([100.0, 94.0, 140.0], after(3))).outcome == "hit"


def test_an_order_on_kite_is_called_off_when_its_stock_no_longer_passes():
    store = answered()
    timing.save(store, {"AAA": {"price": 700.0, "since": "2026-12-21", "until": "2027-01-18"}, "BBB": {"price": 90.0, "since": "2026-12-21", "until": "2027-01-18"}})
    off = lambda: sorted(a["title"] for a in store.alerts() if a["title"].startswith("Cancel"))
    announce(store, [], TODAY.isoformat(), None)
    assert not off() and len(timing.waits(store)) == 2  # nothing was read: nothing is known
    good = place(store, {**row(closes=FAST), "wait": timing.waits(store)["AAA"]})
    announce(store, [good], TODAY.isoformat(), None)
    assert off() == ["Cancel your buy order for BBB"] and list(timing.waits(store)) == ["AAA"]
    announce(store, [{**good, "list": "universe", "buy": None, "reason": "Profit fell."}], TODAY.isoformat(), None)
    assert off() == ["Cancel your buy order for AAA", "Cancel your buy order for BBB"] and not timing.waits(store)
