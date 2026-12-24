"""Kite (read-only) → new trades booked through the gate → feelings check-in → management calls from the chart."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

from app.broker.base import (AccountFunds, AccountStatus, BrokerAccount, BrokerNotConnected, BrokerOrder, BrokerPosition, Fill,
                             Holding, account_value)
from app.broker.kite import KiteAccount, fill_from_kite, funds_from_kite, holding_from_kite, order_from_kite, position_from_kite
from app.calls.desk import CheckInAnswer, TradeDesk
from app.calls.manage import manage_position, untracked_call
from app.core.models import Candle, Quote, Side
from app.data.base import MarketDataProvider
from app.risk.gate import RiskGate
from app.risk.management import ManagementRules, TargetLeg, TradePlan
from app.risk.rules import RiskParams

IST = timezone(timedelta(hours=5, minutes=30))
D0 = datetime(2026, 12, 1, 9, 15, tzinfo=IST)


def _c(i, o, h, lo, c):
    return Candle(ts=D0 + timedelta(days=i), open=o, high=h, low=lo, close=c, volume=1000)


# ---------- Kite JSON mapping ----------

def test_kite_json_maps_to_models():
    o = order_from_kite({"order_id": "151220000000000", "tradingsymbol": "INFY", "exchange": "NSE", "transaction_type": "BUY",
                         "order_type": "LIMIT", "product": "CNC", "quantity": 10, "filled_quantity": 10, "price": 1500,
                         "trigger_price": 0, "average_price": 1499.5, "status": "COMPLETE", "order_timestamp": "2026-12-19 10:15:03"})
    assert o.side == Side.BUY and o.trigger_price is None and o.placed_at.utcoffset() == timedelta(hours=5, minutes=30)
    f = fill_from_kite({"trade_id": "1", "order_id": "151220000000000", "tradingsymbol": "INFY", "transaction_type": "SELL",
                        "quantity": 5, "average_price": 1510.25, "fill_timestamp": "2026-12-19 11:00:00"})
    assert f.side == Side.SELL and f.price == 1510.25 and f.product == "CNC"
    p = position_from_kite({"tradingsymbol": "SBIN", "product": "CNC", "quantity": 3, "average_price": 800, "last_price": 810, "pnl": 30})
    h = holding_from_kite({"tradingsymbol": "TCS", "quantity": 2, "t1_quantity": 1, "average_price": 4000, "last_price": 4100, "pnl": 300})
    fu = funds_from_kite({"equity": {"net": 250000.5, "available": {"live_balance": 200000}, "utilised": {"debits": 50000.5}}})
    assert (p.quantity, h.quantity, fu.cash, fu.used) == (3, 3, 200000, 50000.5)


def test_kite_not_wired_reports_not_connected_and_never_invents_data():
    k = KiteAccount()
    assert k.status().connected is False
    for read in (k.orders, k.trades, k.positions, k.holdings, k.funds):
        try:
            read()
            raise AssertionError("expected BrokerNotConnected")
        except BrokerNotConnected:
            pass


def test_account_value_is_cash_plus_shares():
    holdings = [Holding(symbol="A", quantity=10, average_price=90, last_price=100, pnl=100),
                Holding(symbol="B", quantity=10, average_price=90, last_price=100, pnl=100, sold_today=10)]  # money already in cash
    positions = [BrokerPosition(symbol="C", product="CNC", quantity=5, average_price=200, last_price=210, pnl=50),  # bought today
                 BrokerPosition(symbol="B", product="CNC", quantity=-10, average_price=100, last_price=100, pnl=0),
                 BrokerPosition(symbol="D", product="MIS", quantity=5, average_price=200, last_price=210, pnl=50)]
    assert account_value(AccountFunds(cash=5000, used=0, net=5000), holdings, positions) == 5000 + 1000 + 1050


# ---------- management calls ----------

PLAN = TradePlan(id="plan-1", symbol="X", entry=100, stop=95, targets=[TargetLeg(price=105, close_pct=50), TargetLeg(price=115, close_pct=100)],
                 rules=ManagementRules(stop_mode="trail_structure"))
START = [_c(0, 99, 101, 98, 100)]


def _call(rows, held=100, events=(), swings=()):
    cs = START + [_c(i + 1, *r) for i, r in enumerate(rows)]
    return manage_position(PLAN, cs, 0, held, 100, 100.0, cs[-1].close, swings, events, 0.05)


def test_hold_until_something_happens():
    c = _call([(100, 103, 98, 102)])
    assert c.action == "hold" and c.stop == 95 and c.open_r == 0.4 and "Hold" in c.headline


def test_t1_books_the_partial_and_moves_stop_to_breakeven():
    c = _call([(100, 106, 99.5, 104)])
    assert c.action == "book_partial" and c.book_quantity == 50 and c.stop == 100 and c.t1_hit and c.exit_reason == "target"
    after = _call([(100, 106, 99.5, 104)], held=50)
    assert after.action == "move_stop" and "breakeven" in after.headline


def test_trail_below_new_higher_low_after_bos():
    swings = [NS(kind="low", index=2, price=102, confirmed_index=3)]
    events = [NS(kind="BOS", direction="bullish", index=4)]
    c = _call([(100, 106, 101, 105), (105, 105.5, 102, 103), (103, 104, 102.5, 103.5), (104, 110, 103.5, 109)], held=50,
              swings=swings, events=events)
    assert c.action == "move_stop" and c.stop == round(102 * 0.9995, 2) and "higher low" in c.headline


def test_exit_on_stop_target_or_opposing_choch():
    assert _call([(99, 100, 94, 95)]).action == "exit" and _call([(99, 100, 94, 95)]).exit_reason == "stop"
    assert _call([(100, 116, 99, 114)]).exit_reason == "target"
    c = _call([(100, 103, 97, 97.5)], events=[NS(kind="CHoCH", direction="bearish", index=1)])
    assert c.action == "exit" and c.exit_reason == "opposing_choch" and c.book_quantity == 100


def test_untracked_position_gets_no_plan_call():
    c = untracked_call("TCS", 5, 4000, 4100)
    assert c.action == "no_plan" and c.stop is None


# ---------- the desk: sync, check-ins, calls ----------

class _Feed(MarketDataProvider):
    px = 100.0

    def history(self, symbol, interval="1d", bars=250):
        return []

    def quote(self, symbol):
        return Quote(symbol=symbol, ltp=self.px, change=0, change_pct=0, ts=D0)


class _Kite(BrokerAccount):
    """A connected account with fills the test adds, standing in for Kite once it is wired."""
    name = "kite"

    def __init__(self):
        self.fills: list[Fill] = []

    def status(self):
        return AccountStatus(broker="kite", connected=True, message="Kite live")

    def orders(self) -> list[BrokerOrder]:
        return []

    def trades(self):
        return list(self.fills)

    def positions(self) -> list[BrokerPosition]:
        return []

    def holdings(self):
        return [Holding(symbol="OLD", quantity=4, average_price=50, last_price=55, pnl=20)]

    def funds(self):
        return AccountFunds(cash=999_780, used=0, net=999_780)  # with OLD (4 x 55) the account is worth 10 lakh


def _chart(rows):
    cs = START + [_c(i + 1, *r) for i, r in enumerate(rows)]
    setup = NS(direction="bullish", entry=100.0, stop=95.0, t1=105.0, final=115.0, passed=7, first_failed=None)
    return NS(interval="1d", candles=cs, external=NS(swings=[], events=[]), seven_stage=NS(current=setup, rules_version="v1"))


def old_plan() -> TradePlan:
    """A trade bought on the old 7-step calls, as those saved it."""
    return TradePlan(symbol="X", entry=100, stop=95, targets=[TargetLeg(price=105, close_pct=50, label="T1"), TargetLeg(price=115, close_pct=100)],
                     rules=ManagementRules(stop_mode="trail_structure"), checklist_done=True, entry_model="seven_stage", stages_passed=7, rules_version="v1")


def bought_before(d: TradeDesk, quantity: int = 100, equity: float | None = 1_000_000, at: datetime = D0 + timedelta(hours=1)):
    """The saved event of a buy from before the breakout rules."""
    f = Fill(trade_id="t1", order_id="o1", symbol="X", side=Side.BUY, quantity=quantity, price=100, filled_at=at)
    d._emit("fill", fill=f.model_dump(mode="json"), new_plan=old_plan().model_dump(mode="json"), exit_reason=None, check_in_id="c1", equity=equity, at=at.isoformat())
    return d.pending["c1"]


def test_a_buy_without_a_breakout_call_gets_no_plan():
    kite = _Kite()
    d = TradeDesk(kite, RiskGate(_Feed()), lambda s: _chart([]))
    kite.fills.append(Fill(trade_id="t1", order_id="o1", symbol="X", side=Side.BUY, quantity=10, price=100, filled_at=D0))
    ci = d.sync().check_ins[0]
    assert ci.plan_id is None and next(c for c in d.calls() if c.symbol == "X").action == "no_plan"


def test_new_fills_are_booked_with_a_check_in_and_managed_from_the_chart():
    feed, kite = _Feed(), _Kite()
    g = RiskGate(feed, RiskParams(pause_after_losses=0, max_new_trades_day=0, cooldown_minutes=0), clock=lambda: D0 + timedelta(hours=1))
    rows: list = []
    d = TradeDesk(kite, g, lambda s: _chart(rows))
    at = D0 + timedelta(hours=1)
    ci = bought_before(d)
    kite.fills.append(Fill(trade_id="t1", order_id="o1", symbol="X", side=Side.BUY, quantity=100, price=100, filled_at=at))
    assert ci.phase == "before" and ci.plan_id and "0.05R" in ci.message
    assert d.sync().new_fills == 0  # the same fill is booked once
    d.answer(ci.id, CheckInAnswer(emotion="calm", note="Waited for the sweep, entered at the zone."))
    assert g.records[ci.plan_id].emotions.before == "calm" and not d.pending

    calls = {c.symbol: c for c in d.calls()}
    assert calls["X"].action == "hold" and calls["X"].rule == "old" and calls["X"].stop == 95 and calls["OLD"].action == "no_plan"
    rows.append((100, 106, 99.5, 104))  # T1 trades
    assert d.calls()[0].action == "book_partial"
    kite.fills.append(Fill(trade_id="t2", order_id="o2", symbol="X", side=Side.SELL, quantity=50, price=105, filled_at=at + timedelta(days=1)))
    ci2 = d.sync().check_ins[-1]
    assert ci2.phase == "during" and "+0.50R" in ci2.message and "not a pre-written exit" not in ci2.message
    assert d.calls()[0].action == "move_stop"
    rows.append((104, 104.5, 99, 99.5))  # back to breakeven
    assert d.calls()[0].action == "exit"
    kite.fills.append(Fill(trade_id="t3", order_id="o3", symbol="X", side=Side.SELL, quantity=50, price=100, filled_at=at + timedelta(days=2)))
    ci3 = d.sync().check_ins[-1]
    assert ci3.phase == "after" and g.journal[-1].result_r == 0.5 and g.journal[-1].exit_reason == "stop"


def test_a_buy_against_the_gate_is_still_booked_with_the_broken_rule():
    feed, kite = _Feed(), _Kite()
    g = RiskGate(feed, clock=lambda: D0 + timedelta(hours=1))
    d = TradeDesk(kite, g, lambda s: _chart([]))
    ci = bought_before(d, 5000)
    assert "taken against the gate" in ci.message and g.records[ci.plan_id].refusals
    assert g.held("X") == 5000


def test_unknown_account_value_blocks_a_new_buy_but_still_books_a_fill():
    from app.core.models import OrderRequest
    g = RiskGate(_Feed(), clock=lambda: D0 + timedelta(hours=1))
    d = TradeDesk(_Kite(), g, lambda s: _chart([]))
    pid = g.create_plan(old_plan()).id
    assert "log in to Kite" in g.check(OrderRequest(symbol="X", side=Side.BUY, quantity=1, plan_id=pid))
    ci = bought_before(d, 5000, equity=None)  # saved before this field existed
    rec = g.records[ci.plan_id]
    assert g.held("X") == 5000 and rec.risk_pct is None and not rec.refusals and ci.message == "risk ₹25,000"


# ---------- holdings from before the app, saved state ----------

def _swing_chart(rows=()):
    """A chart whose structure has a swing low at 48 and swing highs at 60 and 70, last close 55."""
    cs = [_c(0, 50, 56, 48, 55)] + [_c(i + 1, *r) for i, r in enumerate(rows)]
    swings = [NS(kind="low", index=0, price=48.0, confirmed_index=0), NS(kind="high", index=0, price=60.0, confirmed_index=0),
              NS(kind="high", index=0, price=70.0, confirmed_index=0)]
    return NS(interval="1d", candles=cs, external=NS(swings=swings, events=[]), seven_stage=NS(current=None, rules_version="v1"))


def test_holdings_from_before_the_app_are_adopted_and_managed():
    from app.cloud.store import MemoryStore
    feed, kite = _Feed(), _Kite()
    feed.px = 55.0
    store = MemoryStore()
    g = RiskGate(feed, clock=lambda: D0)
    d = TradeDesk(kite, g, lambda s: _swing_chart(), store)
    s = d.sync()
    assert s.adopted == ["OLD"] and not s.booked and not d.pending  # no feelings dialog for an old holding
    plan = g.open_plan_for("OLD")
    assert plan.entry == 55.0 and plan.stop == round(48 * 0.9995, 2) and [t.price for t in plan.targets] == [60, 70]
    rec = g.records[plan.id]
    assert rec.adopted and rec.kite_avg_price == 50 and g.held("OLD") == 4
    assert g.guard().new_trades_today == 0  # not counted as a new trade
    call = d.calls()[0]
    assert call.adopted and call.action == "hold" and call.stop == plan.stop
    assert d.sync().adopted == []  # once
    # a fresh process gets the same state from the store
    g2 = RiskGate(feed, clock=lambda: D0)
    TradeDesk(kite, g2, lambda s: _swing_chart(), store)
    assert g2.held("OLD") == 4 and g2.open_plan_for("OLD").stop == plan.stop


def test_no_swing_low_under_the_price_means_no_adoption():
    feed, kite = _Feed(), _Kite()
    d = TradeDesk(kite, RiskGate(feed), lambda s: _chart([]))
    assert d.sync().adopted == [] and d.calls()[0].action == "no_plan"


def test_a_tracked_position_gone_from_kite_is_booked_out():
    feed, kite = _Feed(), _Kite()
    feed.px = 55.0
    g = RiskGate(feed, clock=lambda: D0)
    d = TradeDesk(kite, g, lambda s: _swing_chart())
    d.sync()
    kite.holdings = lambda: []  # sold on a day the app did not read
    s = d.sync()
    assert s.closed_outside == ["OLD"] and g.held("OLD") == 0 and g.journal[-1].exit_reason == "closed_outside"


def test_answers_and_gate_settings_survive_a_restart():
    from app.cloud.store import MemoryStore
    feed, kite, store = _Feed(), _Kite(), MemoryStore()
    params = RiskParams(pause_after_losses=0, max_new_trades_day=0, cooldown_minutes=0)
    d = TradeDesk(kite, RiskGate(feed, params, clock=lambda: D0 + timedelta(hours=1)), lambda s: _chart([]), store)
    ci = bought_before(d)
    store.once("deskfill#t1")
    kite.fills.append(Fill(trade_id="t1", order_id="o1", symbol="X", side=Side.BUY, quantity=100, price=100, filled_at=D0 + timedelta(hours=1)))
    d.answer(ci.id, CheckInAnswer(emotion="anxious", note="Late entry."))
    d.set_params(params.model_copy(update={"risk_pct": 0.5}))
    g2 = RiskGate(feed, params, clock=lambda: D0 + timedelta(hours=1))
    d2 = TradeDesk(kite, g2, lambda s: _chart([]), store)
    assert g2.params.risk_pct == 0.5 and not d2.pending and g2.records[ci.plan_id].emotions.before == "anxious"
    assert d2.sync().new_fills == 0  # the fill is not booked again
    # an event another process saved is picked up on the next read
    d2.set_params(params.model_copy(update={"risk_pct": 2.0}))
    d.refresh()
    assert d.gate.params.risk_pct == 2.0
