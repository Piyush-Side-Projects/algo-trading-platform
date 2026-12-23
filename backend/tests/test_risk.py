"""Risk management: sizing, stops, loss limits, the gate and plan rules."""
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.risk.gate import RiskGate
from app.risk.management import Amendment, ManagementRules, TargetLeg, TradePlan, amend_plan, exit_check, simulate_plan
from app.core.models import Candle, OrderRequest, Quote, Side
from app.data.base import MarketDataProvider
from app.main import app
from app.risk.rules import RiskParams, check_stop, size_position
from tests.helpers import submit

client = TestClient(app)
NOCAP = RiskParams(max_position_pct=100)


# ---------- position size: the BTC example ----------


def test_size_rounds_down_and_respects_position_cap():
    s = size_position(100_000, 101, 98, RiskParams(risk_pct=1, max_position_pct=100))  # 1000 / 3 = 333.3
    assert s.shares == 333 and s.actual_risk <= s.risk_amount
    capped = size_position(100_000, 101, 98, RiskParams(max_position_pct=25))  # 25% cap = ₹25,000 → 247 shares
    assert capped.shares == 247 and capped.capped_by == "max position size" and capped.actual_risk_r < 1
    assert size_position(100_000, 101, 98, NOCAP, available_cash=10_000).shares == 99


def test_risk_pct_bounds():
    with pytest.raises(ValueError):
        RiskParams(risk_pct=5)


# ---------- stop rules ----------

def test_stop_from_structure_not_money():
    ok = check_stop("bullish", 6_400, 6_320, invalidation=6_340, sweep_extreme=6_330)
    assert ok.verdict == "ok" and ok.structural_stop == round(6_330 * 0.9995, 2)
    inside = check_stop("bullish", 6_400, 6_335, invalidation=6_340, sweep_extreme=6_330)  # above the sweep wick
    assert inside.verdict == "reject" and not next(c for c in inside.checks if c.name == "at_invalidation").passed
    far = check_stop("bullish", 6_400, 6_100, invalidation=6_340, avg_range=60)  # a fixed ₹300 stop, 4 ranges past
    assert far.verdict == "flag" and not next(c for c in far.checks if c.name == "not_fixed_distance").passed
    tight = check_stop("bullish", 100, 99.9, invalidation=99.95, avg_range=2)
    assert not next(c for c in tight.checks if c.name == "not_too_tight").passed
    widened = check_stop("bullish", 6_400, 6_300, invalidation=6_340, previous_stop=6_320)
    assert widened.verdict == "reject"
    short = check_stop("bearish", 100, 103, invalidation=102.5)
    assert short.verdict == "ok"


# ---------- drawdown, recovery, expectancy, R ----------


# ---------- trade management ----------

T0 = datetime(2026, 12, 1, tzinfo=timezone.utc)


def _bars(rows):
    return [Candle(ts=T0 + timedelta(days=k), open=o, high=h, low=lo, close=c, volume=1000) for k, (o, h, lo, c) in enumerate(rows)]


class _Sw:
    def __init__(self, index, price, confirmed_index, kind="low"):
        self.index, self.price, self.confirmed_index, self.kind = index, price, confirmed_index, kind


# ---------- risk gate (any broker): R results and loss limits ----------

class _Feed(MarketDataProvider):
    def __init__(self):
        self.px = 100.0

    def history(self, symbol, interval="1d", bars=250):
        return []

    def quote(self, symbol):
        return Quote(symbol=symbol, ltp=self.px, change=0, change_pct=0, ts=T0)


def test_gate_records_r_and_blocks_new_buys_at_the_daily_limit():
    feed = _Feed()
    now = [datetime(2026, 12, 15, 5, 0, tzinfo=timezone.utc)]  # Tuesday 10:30 IST
    b = RiskGate(feed, RiskParams(pause_after_losses=0, max_new_trades_day=0, cooldown_minutes=0, journal_after_loss=0, halve_after_losses=0), clock=lambda: now[0], equity=1_000_000)
    plan = lambda: b.create_plan(_plan()).id
    for _ in range(3):  # (the 2-loss pause, cooling-off, journal check and half risk are off here to reach the -3R limit)  # three 1R losers: buy 100 at 100 with stop 98 → ₹200 risk; sell at 98
        feed.px = 100
        o = submit(b, OrderRequest(symbol="X", side=Side.BUY, quantity=100, plan_id=plan()))
        assert o.status == "FILLED"
        feed.px = 98
        s = submit(b, OrderRequest(symbol="X", side=Side.SELL, quantity=100, exit_reason="stop"))
        assert "-1.00R" in s.message
    st = b.risk_status()
    assert st.day_r == -3 and st.blocked
    feed.px = 100
    assert submit(b, OrderRequest(symbol="X", side=Side.BUY, quantity=1, plan_id=plan())).status == "REJECTED"
    now[0] += timedelta(days=1)  # next day: day limit clears, week is at -3R of -6R
    st = b.risk_status()
    assert not st.blocked and st.week_r == -3
    assert submit(b, OrderRequest(symbol="X", side=Side.BUY, quantity=1, plan_id=plan())).status == "FILLED"
    assert len(b.journal) == 3 and all(e.result_r == -1 for e in b.journal)


def _plan(stop=98, targets=((106, 100),), **rules):
    return TradePlan(symbol="X", entry=100, stop=stop, targets=[TargetLeg(price=p, close_pct=c) for p, c in targets],
                     rules=ManagementRules(**rules), setup_grade="B", checklist_done=True)


def test_gate_rules_and_stop_never_widens():
    feed = _Feed()
    b = RiskGate(feed, equity=1_000_000)
    buy = lambda **k: submit(b, OrderRequest(symbol="X", side=Side.BUY, **k))
    assert "write the trade plan first" in buy(quantity=10).message
    with pytest.raises(ValueError):
        _plan(stop=101)  # stop on the wrong side: the plan itself is invalid
    with pytest.raises(ValueError):
        _plan(targets=((95, 100),))  # target below entry
    big = buy(quantity=3000, plan_id=b.create_plan(_plan(stop=95)).id)  # ₹15,000 risk > 1R ₹10,000
    assert big.status == "REJECTED" and "2,000 shares or fewer" in big.message
    assert "max position" in buy(quantity=6000, plan_id=b.create_plan(_plan(stop=99)).id).message  # ₹6 lakh > 50% cap
    pid = b.create_plan(_plan(stop=95)).id
    assert buy(quantity=10, plan_id=pid).status == "FILLED" and b.plans[pid].locked
    assert "already" in buy(quantity=1, plan_id=b.create_plan(_plan()).id).message  # one plan per symbol
    assert "already" not in buy(quantity=1, plan_id=pid).message and buy(quantity=1, plan_id=pid).status == "REJECTED"  # used plan
    assert b.amend(pid, Amendment(stop=97)).accepted and b.plans[pid].stop == 97
    assert not b.amend(pid, Amendment(stop=96)).accepted  # a stop never widens
    res = b.amend(pid, Amendment(targets=[TargetLeg(price=120, close_pct=100)]))
    assert not res.accepted and "locked" in res.errors[0]  # target moved mid-trade
    s = submit(b, OrderRequest(symbol="X", side=Side.SELL, quantity=10, exit_reason="nervous"))
    assert "not a pre-written exit" in s.message and b.journal[-1].warnings


def test_max_position_cap_is_configurable_50_default_25_for_live():
    from app.config import Settings
    feed = _Feed()
    assert Settings().max_position_pct == 50 and RiskParams().max_position_pct == 50
    assert Settings(max_position_pct=25).max_position_pct == 25  # ALGO_MAX_POSITION_PCT=25
    order = lambda g: submit(g, OrderRequest(symbol="X", side=Side.BUY, quantity=3000, plan_id=g.create_plan(_plan(stop=99)).id))
    assert order(RiskGate(feed, equity=1_000_000)).status == "FILLED"  # ₹3 lakh = 30% of equity, under 50%
    tight = RiskGate(feed, RiskParams(max_position_pct=25), equity=1_000_000)
    o = order(tight)
    assert o.status == "REJECTED" and "max position size (₹250,000, 25% of equity)" in o.message
    # sizing follows the same cap: a tight stop is cut below 1R rather than concentrated
    s = size_position(1_000_000, 100, 99.5, RiskParams(max_position_pct=25))
    assert s.shares_by_risk == 20_000 and s.shares == 2_500 and s.actual_risk_r == 0.125
    with pytest.raises(ValueError):
        RiskParams(max_position_pct=0)


def test_max_position_cap_api_runtime_change():
    cur = client.get("/api/risk").json()["params"]
    assert cur["max_position_pct"] == 50
    r = client.put("/api/risk", json={**cur, "max_position_pct": 25}).json()
    assert r["params"]["max_position_pct"] == 25
    client.put("/api/risk", json=cur)


# ---------- trade management ----------


class _Ev:
    def __init__(self, kind, direction, index):
        self.kind, self.direction, self.index = kind, direction, index


def test_early_exits_and_breakeven_only_after_bos():
    rows = [(100, 100.5, 99.5, 100)] + [(100, 101, 99.6, 100.4)] * 14
    cs = _bars(rows)
    plan = _plan(targets=((106, 100),), time_stop_candles=12, time_stop_progress_r=1.0)
    life = simulate_plan(plan, cs, 0, 100)
    assert life.exit_reason.startswith("time stop") and life.events[-1].index == 12
    z = simulate_plan(_plan(exit_zone_close=100.5), _bars([(100, 100.5, 99.5, 100), (100, 101, 99, 100.2)]), 0, 100)
    assert z.exit_reason.startswith("closed back through the zone")
    ch = simulate_plan(_plan(), cs, 0, 100, events=[_Ev("CHoCH", "bearish", 3)])
    assert ch.exit_reason.startswith("opposing CHoCH") and ch.events[-1].index == 3
    news = simulate_plan(_plan(news_dates=[cs[5].ts.date()]), cs, 0, 100)
    assert news.exit_reason.startswith("major scheduled event") and news.events[-1].index == 4
    # breakeven mode without a written level: the stop moves only on a BOS in favour, not on a +1R pop
    pop = _bars([(100, 100, 100, 100), (100, 102.5, 99.9, 102), (102, 102, 99, 99.5), (99.5, 99.5, 97, 97)])
    hope = simulate_plan(_plan(), pop, 0, 100)
    assert hope.stop_moves == 0 and hope.result_r == -1
    bos = simulate_plan(_plan(), pop, 0, 100, events=[_Ev("BOS", "bullish", 1)])
    assert bos.stop_moves == 1 and bos.result_r == 0


def test_mistakes_are_refused_or_flagged():
    open_plan = _plan(timeframe="1d").model_copy(update={"locked": True, "status": "open"})
    assert not amend_plan(open_plan, Amendment(stop=97)).accepted  # widened
    early = amend_plan(open_plan, Amendment(stop=100, bos_confirmed=False), current_price=101)
    assert early.accepted and any("Breakeven before a BOS" in w for w in early.warnings)
    tf = amend_plan(open_plan, Amendment(stop=99, timeframe="5m"), current_price=101)
    assert any("entry timeframe" in w for w in tf.warnings)
    assert not amend_plan(open_plan, Amendment(targets=[TargetLeg(price=110, close_pct=100)])).accepted
    assert amend_plan(_plan(), Amendment(targets=[TargetLeg(price=110, close_pct=100)])).accepted  # fine before entry
    assert exit_check(open_plan, "time_stop", 1) == [] and len(exit_check(open_plan, "two red candles", 1)) == 2


# ---------- API ----------

