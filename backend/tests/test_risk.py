"""Risk management (video 20)."""
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.broker.demo import DemoBroker
from app.risk.gate import RiskGate
from app.risk.management import (Amendment, ManagementRules, TargetLeg, TradePlan, amend_plan, exit_check, partial_maths,
                                 simulate_plan, video_example)
from app.core.models import Candle, OrderRequest, Quote, Side
from app.data.base import MarketDataProvider
from app.main import app
from app.risk.rules import (RiskParams, check_stop, equity_in_r, expectancy, losing_streak, manage_trade, recovery_needed,
                            size_position)

client = TestClient(app)
NOCAP = RiskParams(max_position_pct=100)


# ---------- position size: the video's BTC example ----------

def test_video_btc_example_formula():
    # $10,000 account, 1% = $100. Entry 64,000, stop 63,200 → 0.125 BTC; tighter stop 63,600 → 0.25 BTC.
    assert size_position(10_000, 64_000, 63_200, NOCAP).exact_size == 0.125
    assert size_position(10_000, 64_000, 63_600, NOCAP).exact_size == 0.25


def test_video_example_in_inr_whole_shares():
    # Same numbers as an NSE stock: ₹10,00,000 account, 1% = ₹10,000 (1R), entry ₹6,400.
    std = size_position(1_000_000, 6_400, 6_320, NOCAP)  # stop below sweep + buffer: ₹80 a share
    assert (std.risk_amount, std.stop_distance, std.shares, std.actual_risk) == (10_000, 80, 125, 10_000)
    assert std.capital_required == 800_000 and std.warnings == []
    assert std.shares * (6_640 - 6_400) == 30_000  # target ₹6,640 = +3R
    tight = size_position(1_000_000, 6_400, 6_360, NOCAP)  # tighter stop: ₹40 → double the shares, same ₹ risk
    assert tight.shares_by_risk == 250
    # 250 × ₹6,400 = ₹16 lakh: more than the account. Delivery has no leverage, so it is cut and risks less, never more.
    assert tight.shares == 156 and tight.capped_by == "available cash" and tight.actual_risk <= 10_000
    assert tight.warnings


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

def test_losing_streak_and_recovery_match_the_video():
    assert losing_streak(10, 1)[-1].drawdown_pct == pytest.approx(9.56, abs=0.01)  # "~9.5%"
    assert losing_streak(10, 10)[-1].drawdown_pct == pytest.approx(65.13, abs=0.01)  # "~65%"
    assert recovery_needed(50) == pytest.approx(100)
    assert recovery_needed(65) == pytest.approx(185.7, abs=0.1)  # "nearly 186%"


def test_expectancy_40pct_at_2r():
    e = expectancy(40, 2, 1, 100, 1)
    assert (e.win_r_total, e.loss_r_total, e.net_r, e.approx_return_pct) == (80, -60, 20, 20)
    assert e.breakeven_win_rate == pytest.approx(33.33, abs=0.01)


def test_one_r_recomputed_after_each_result():
    steps = equity_in_r([-1, 2], 10_000, 1)
    assert steps[0].one_r == 100 and steps[0].equity == 9_900
    assert steps[1].one_r == 99 and steps[1].equity == 10_098  # "next 1% risk is $99"


# ---------- trade management ----------

T0 = datetime(2026, 12, 1, tzinfo=timezone.utc)


def _bars(rows):
    return [Candle(ts=T0 + timedelta(days=k), open=o, high=h, low=lo, close=c, volume=1000) for k, (o, h, lo, c) in enumerate(rows)]


class _Sw:
    def __init__(self, index, price, confirmed_index, kind="low"):
        self.index, self.price, self.confirmed_index, self.kind = index, price, confirmed_index, kind


def test_breakeven_and_trail_only_move_toward_profit():
    # Entry 100, stop 98 (2 = 1R), target 106. Price reaches 102.5 (+1.25R), dips to 99.5, then falls to 97.
    rows = [(100, 100, 100, 100), (100, 102.5, 99.8, 102), (102, 102.2, 100.6, 101), (101, 101.5, 99.5, 100), (100, 100, 97, 97)]
    cs = _bars(rows)
    fixed = manage_trade(cs, "bullish", 0, 100, 98, 106, p=RiskParams(management=0))
    assert (fixed.outcome, fixed.result_r) == ("stopped", -1.0)
    be = manage_trade(cs, "bullish", 0, 100, 98, 106, p=RiskParams(management=1))
    assert (be.outcome, be.result_r) == ("breakeven", 0.0) and be.stop_path[-1][1] == 100
    trail = manage_trade(cs, "bullish", 0, 100, 98, 106, [_Sw(2, 100.6, 3), _Sw(1, 97, 2)], RiskParams(management=2, stop_buffer_pct=0))
    assert trail.outcome == "trailed" and trail.result_r == pytest.approx(0.3) and all(
        b[1] >= a[1] for a, b in zip(trail.stop_path, trail.stop_path[1:]))  # the lower swing never lowers the stop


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
    b = RiskGate(DemoBroker(feed, 1_000_000), feed, RiskParams(pause_after_losses=0, max_new_trades_day=0, cooldown_minutes=0, journal_after_loss=0, halve_after_losses=0), clock=lambda: now[0])
    plan = lambda: b.create_plan(_plan()).id
    for _ in range(3):  # (the 2-loss pause, cooling-off, journal check and half risk are off here to reach the -3R limit)  # three 1R losers: buy 100 at 100 with stop 98 → ₹200 risk; sell at 98
        feed.px = 100
        o = b.place_order(OrderRequest(symbol="X", side=Side.BUY, quantity=100, plan_id=plan()))
        assert o.status == "FILLED"
        feed.px = 98
        s = b.place_order(OrderRequest(symbol="X", side=Side.SELL, quantity=100, exit_reason="stop"))
        assert "-1.00R" in s.message
    st = b.risk_status()
    assert st.day_r == -3 and st.blocked
    feed.px = 100
    assert b.place_order(OrderRequest(symbol="X", side=Side.BUY, quantity=1, plan_id=plan())).status == "REJECTED"
    now[0] += timedelta(days=1)  # next day: day limit clears, week is at -3R of -6R
    st = b.risk_status()
    assert not st.blocked and st.week_r == -3
    assert b.place_order(OrderRequest(symbol="X", side=Side.BUY, quantity=1, plan_id=plan())).status == "FILLED"
    assert len(b.journal) == 3 and all(e.result_r == -1 for e in b.journal)


def _plan(stop=98, targets=((106, 100),), **rules):
    return TradePlan(symbol="X", entry=100, stop=stop, targets=[TargetLeg(price=p, close_pct=c) for p, c in targets],
                     rules=ManagementRules(**rules), setup_grade="B", checklist_done=True)


def test_gate_order_rules_and_stop_never_widens():
    feed = _Feed()
    b = RiskGate(DemoBroker(feed, 1_000_000), feed)
    buy = lambda **k: b.place_order(OrderRequest(symbol="X", side=Side.BUY, **k))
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
    assert b.set_stop("X", 97).stop == 97 and b.plans[pid].stop == 97
    with pytest.raises(ValueError):
        b.set_stop("X", 96)
    res = b.amend(pid, Amendment(targets=[TargetLeg(price=120, close_pct=100)]))
    assert not res.accepted and "locked" in res.errors[0]  # target moved mid-trade
    s = b.place_order(OrderRequest(symbol="X", side=Side.SELL, quantity=10, exit_reason="nervous"))
    assert "not a pre-written exit" in s.message and b.journal[-1].warnings


def test_max_position_cap_is_configurable_50_default_25_for_live():
    from app.broker import get_broker
    from app.config import Settings
    feed = _Feed()
    assert Settings().max_position_pct == 50 and RiskParams().max_position_pct == 50
    assert Settings(max_position_pct=25).max_position_pct == 25  # ALGO_MAX_POSITION_PCT=25
    order = lambda g: g.place_order(OrderRequest(symbol="X", side=Side.BUY, quantity=3000, plan_id=g.create_plan(_plan(stop=99)).id))
    assert order(get_broker("demo", feed, 1_000_000)).status == "FILLED"  # ₹3 lakh = 30% of equity, under 50%
    tight = get_broker("demo", feed, 1_000_000, max_position_pct=25)
    o = order(tight)
    assert o.status == "REJECTED" and "max position size (₹250,000, 25% of equity)" in o.message
    # sizing follows the same cap: a tight stop is cut below 1R rather than concentrated
    s = size_position(1_000_000, 100, 99.5, RiskParams(max_position_pct=25))
    assert s.shares_by_risk == 20_000 and s.shares == 2_500 and s.actual_risk_r == 0.125
    with pytest.raises(ValueError):
        RiskParams(max_position_pct=0)


def test_max_position_cap_api_runtime_change():
    client.post("/api/broker/reset")
    cur = client.get("/api/broker/risk").json()["params"]
    assert cur["max_position_pct"] == 50
    r = client.put("/api/broker/risk", json={**cur, "max_position_pct": 25}).json()
    assert r["params"]["max_position_pct"] == 25
    client.put("/api/broker/risk", json=cur)


# ---------- trade management (video 21) ----------

def test_video21_example_a_and_b_in_inr():
    plan, cs, shares = video_example("A")
    a = simulate_plan(plan, cs, 0, shares)
    kinds = [(e.kind, e.price, e.shares) for e in a.events]
    assert kinds == [("entry", 6400, 125), ("partial", 6480, 62), ("stop_moved", 6400, 0), ("target", 6640, 63)]
    # pullback to 6,430-6,440 before the 6,520 break: stop stayed at 6,320 (moved only on candle 4's close)
    assert next(e for e in a.events if e.kind == "stop_moved").index == 4
    assert a.result_r == pytest.approx(2.0, abs=0.01)  # T1 +0.5R + T2 +1.5R (62/63 shares: 0.496 + 1.512)
    plan, cs, shares = video_example("B")
    b = simulate_plan(plan, cs, 0, shares)
    assert b.events[-1].kind == "stop" and b.events[-1].price == 6400 and b.result_r == pytest.approx(0.5, abs=0.01)


def test_partial_maths_matches_the_video():
    t, be, sl = partial_maths(50, 1, 3)
    assert (t.full_r, t.partial_r) == (3, 2) and (be.full_r, be.partial_r) == (0, 0.5) and sl.partial_r == -1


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

def test_risk_api_plan_tools_account():
    client.post("/api/broker/reset")
    plan = client.post("/api/risk/plan", json={"entry": 6400, "stop": 6320, "target": 6640, "invalidation": 6330,
                                               "equity": 1_000_000, "params": {"max_position_pct": 100}}).json()
    assert plan["size"]["shares"] == 125 and plan["target_r"] == 3 and plan["ready"] and len(plan["checklist"]) == 5
    bad = client.post("/api/risk/plan", json={"entry": 6400, "stop": 6390, "invalidation": 6330, "equity": 1_000_000}).json()
    assert not bad["ready"] and bad["stop"]["verdict"] == "reject"
    t = client.post("/api/risk/tools", json={}).json()
    assert t["expectancy"]["net_r"] == 20 and len(t["streak_compare"]) == 10
    acc = client.post("/api/risk/account", json={"symbol": "INFY", "interval": "1d", "risk": {"management": 2}}).json()
    assert acc["management"] == "trail below swings" and all(x["shares"] >= 0 for x in acc["trades"])
    assert {p["name"] for p in client.get("/api/risk/params").json()} >= {"risk_pct", "daily_limit_r", "weekly_limit_r"}
    assert client.get("/api/broker/risk").json()["status"]["blocked"] is False
    ex = client.get("/api/risk/example/A").json()
    assert ex["lifecycle"]["result_r"] == pytest.approx(2.0, abs=0.01)
    assert client.post("/api/risk/partials", json={}).json()[0]["partial_r"] == 2
    st = client.post("/api/risk/styles", json={"symbol": "INFY", "interval": "1d"}).json()
    assert len(st["stats"]) == 4 and "30 to 50" in st["note"]
