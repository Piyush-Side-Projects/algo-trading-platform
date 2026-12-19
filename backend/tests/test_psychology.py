"""Trading psychology (video 22)."""
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.broker.demo import DemoBroker
from app.core.models import OrderRequest, Quote, Side
from app.data.base import MarketDataProvider
from app.main import app
from app.risk.gate import RiskGate
from app.risk.management import Amendment, ManagementRules, TargetLeg, TradePlan
from app.risk.psychology import Emotions, PsychParams, behaviour_flags, fingerprint, three_traders
from app.risk.rules import RiskParams

client = TestClient(app)
T0 = datetime(2026, 12, 15, 5, 0, tzinfo=timezone.utc)  # Tuesday 10:30 IST


class _Feed(MarketDataProvider):
    def __init__(self):
        self.px = 100.0

    def history(self, symbol, interval="1d", bars=250):
        return []

    def quote(self, symbol):
        return Quote(symbol=symbol, ltp=self.px, change=0, change_pct=0, ts=T0)


def _plan(sym="X", entry=100, stop=98, targets=(106,), **kw):
    return TradePlan(symbol=sym, entry=entry, stop=stop, targets=[TargetLeg(price=t, close_pct=100 if k == len(targets) - 1 else 50)
                                                                 for k, t in enumerate(targets)], rules=ManagementRules(),
                     **{"setup_grade": "B", "checklist_done": True, **kw})


def _gate(**params):
    feed, now = _Feed(), [T0]
    # video 23's cooling-off, journal sentence and half-risk rules are tested in test_tilt.py; off here
    params = {"cooldown_minutes": 0, "journal_after_loss": 0, "halve_after_losses": 0, **params}
    g = RiskGate(DemoBroker(feed, 1_000_000), feed, RiskParams(**params), clock=lambda: now[0])
    return g, feed, now


def _trade(g, feed, sym, exit_px, qty=100, entry_px=100, reason="stop", **plan_kw):
    feed.px = entry_px
    pid = g.create_plan(_plan(sym, **plan_kw)).id
    o = g.place_order(OrderRequest(symbol=sym, side=Side.BUY, quantity=qty, plan_id=pid))
    if o.status != "FILLED":
        return pid, o
    feed.px = exit_px
    g.place_order(OrderRequest(symbol=sym, side=Side.SELL, quantity=qty, exit_reason=reason))
    return pid, o


# ---------- guardrails ----------

def test_two_losses_in_a_row_pause_until_next_session():
    g, feed, now = _gate()
    _trade(g, feed, "A", 98)
    assert not g.guard().blocked
    _trade(g, feed, "B", 98)
    st = g.guard()
    assert st.blocked and st.losses_in_a_row_today == 2 and "step away" in st.reason
    _, o = _trade(g, feed, "C", 98)
    assert o.status == "REJECTED" and "losses in a row" in o.message
    now[0] += timedelta(days=1)
    assert not g.guard().blocked


def test_win_breaks_the_streak():
    g, feed, _ = _gate(max_new_trades_day=0)
    _trade(g, feed, "A", 98)
    _trade(g, feed, "B", 101, reason="target")
    _trade(g, feed, "C", 98)
    assert g.guard().losses_in_a_row_today == 1 and not g.guard().blocked


def test_no_sizing_up_after_a_big_win_or_stop_for_the_day():
    g, feed, _ = _gate()
    _trade(g, feed, "A", 106, qty=100, reason="target")  # ₹200 risk (0.02%), +3R
    st = g.guard()
    assert st.big_win_today_r == 3 and st.max_risk_pct_now == pytest.approx(0.02, abs=1e-3)
    _, o = _trade(g, feed, "B", 101, qty=200)  # double the risk
    assert o.status == "REJECTED" and "no sizing up" in o.message
    _, o = _trade(g, feed, "C", 101, qty=100, reason="target")
    assert o.status == "FILLED"
    g2, feed2, _ = _gate(after_big_win=2)
    _trade(g2, feed2, "A", 106, reason="target")
    assert g2.guard().blocked and "stop for the day" in g2.guard().reason


def test_daily_new_trade_cap_and_switches_off():
    g, feed, _ = _gate(max_new_trades_day=2, pause_after_losses=0)
    _trade(g, feed, "A", 101, reason="target")
    _trade(g, feed, "B", 101, reason="target")
    _, o = _trade(g, feed, "C", 101)
    assert o.status == "REJECTED" and "overtrading" in o.message
    g, feed, _ = _gate(max_new_trades_day=0, pause_after_losses=0)
    for s in "ABCD":
        assert _trade(g, feed, s, 101, reason="target")[1].status == "FILLED"


# ---------- fear / greed flags ----------

def _flags(g, pid):
    return {f.code for f in behaviour_flags(g.records[pid], list(g.records.values()), g.params.risk_pct, g.params.big_win_r)}


def test_fear_flags_from_the_record():
    g, feed, _ = _gate(pause_after_losses=0)
    # late entry (planned 100, filled 101 = 0.5R late) and an early exit of a winner for no written reason
    pid, _ = _trade(g, feed, "A", 103, entry_px=101, reason="red candle", targets=(104, 106))
    f = _flags(g, pid)
    assert {"late_entry", "early_exit"} <= f
    # tight stop: inside the invalidation level and under half an average range
    pid = g.create_plan(_plan("B", stop=99.8, invalidation=99.5, avg_range=2)).id
    assert "tight_stop" in _flags(g, pid)
    # skipped a valid setup right after a loss
    _trade(g, feed, "C", 98)
    pid = g.create_plan(_plan("D")).id
    g.cancel_plan(pid)
    assert "skipped_after_loss" in _flags(g, pid)
    # breakeven before a BOS
    feed.px = 100
    pid = g.create_plan(_plan("E")).id
    g.place_order(OrderRequest(symbol="E", side=Side.BUY, quantity=10, plan_id=pid))
    feed.px = 101
    g.amend(pid, Amendment(stop=100))
    assert "early_breakeven" in _flags(g, pid)


def test_greed_flags_from_the_record():
    g, feed, _ = _gate(pause_after_losses=0, max_new_trades_day=0, after_big_win=0)
    # oversizing refused by the gate (₹20,000 risk vs 1R ₹10,000), then a normal size
    feed.px = 100
    pid = g.create_plan(_plan("A")).id
    assert g.place_order(OrderRequest(symbol="A", side=Side.BUY, quantity=10_000, plan_id=pid)).status == "REJECTED"
    assert "oversizing" in _flags(g, pid)
    g.place_order(OrderRequest(symbol="A", side=Side.BUY, quantity=100, plan_id=pid))
    feed.px = 101
    g.amend(pid, Amendment(targets=[TargetLeg(price=120, close_pct=100)]))  # moved target mid-trade (refused)
    g.amend(pid, Amendment(stop=97))  # widened stop (refused): holding a loser
    f = _flags(g, pid)
    assert {"moved_target", "holding_loser"} <= f
    # FOMO: filled at 104 with the target at 106: 0.33R left
    pid, _ = _trade(g, feed, "B", 106, entry_px=104, reason="target")
    assert "fomo_chase" in _flags(g, pid)
    # overtrading after a big win: a new trade the same day as a +3R win
    _trade(g, feed, "C", 106, reason="target")
    pid, _ = _trade(g, feed, "D", 101, reason="target")
    assert "overtrading_after_win" in _flags(g, pid)


def test_clean_planned_trade_has_no_flags():
    g, feed, _ = _gate()
    pid, _ = _trade(g, feed, "A", 106, reason="target", invalidation=98.5, avg_range=2)
    assert _flags(g, pid) == set()


# ---------- emotion journal ----------

def test_emotional_fingerprint():
    g, feed, now = _gate(pause_after_losses=0, max_new_trades_day=0, after_big_win=0)
    for k in range(6):
        anxious = k % 2 == 0
        pid, _ = _trade(g, feed, f"S{k}", 98 if anxious else 104, reason="stop" if anxious else "target")
        g.set_emotions(pid, Emotions(before="anxious" if anxious else "calm", after="frustrated" if anxious else "calm"))
        now[0] += timedelta(days=1)
    fp = fingerprint(list(g.records.values()), {}, PsychParams(fingerprint_trades=20))
    before = {r.emotion: r for r in fp.rows if r.phase == "before"}
    assert before["anxious"].avg_r == -1 and before["calm"].avg_r == 2 and before["anxious"].win_rate == 0
    assert not fp.meaningful and any("anxious average -1.00R" in i for i in fp.insights)
    assert any("20-30" in i for i in fp.insights)


# ---------- three traders ----------

def test_three_traders_replay():
    _, runs = three_traders()
    by = {r.name: r for r in runs}
    assert (by["Fearful"].result_r, by["Fearful"].exit_price) == (-1.0, 6420)  # stopped on the normal pullback
    assert by["Planned"].result_r == 3.0 and by["Planned"].pnl == 30_000
    g = by["Greedy"]
    assert g.risk_pct == 4 and g.shares == 500 and g.result_own_r == 0.25  # 4x the risk, a quarter R of it
    assert g.capital > 1_000_000  # this size is impossible in delivery; the gate would refuse it


# ---------- API ----------

def test_psychology_api():
    client.post("/api/broker/reset")
    ltp = next(q["ltp"] for q in client.get("/api/watchlist").json() if q["symbol"] == "TCS")
    plan = client.post("/api/broker/plans", json={"symbol": "TCS", "entry": ltp, "stop": round(ltp * 0.97, 2),
                                                  "targets": [{"price": round(ltp * 1.09, 2), "close_pct": 100}],
                                                  "setup_grade": "B", "checklist_done": True}).json()
    r = client.put(f"/api/broker/plans/{plan['id']}/emotions", json={"before": "calm"}).json()
    assert r["emotions"]["before"] == "calm"
    assert client.put(f"/api/broker/plans/{plan['id']}/emotions", json={"before": "angry"}).status_code == 400
    # feelings live on the trade journal row (Piyush: the emotion journal is part of the trade journal)
    assert client.post("/api/broker/orders", json={"symbol": "TCS", "side": "BUY", "quantity": 1, "plan_id": plan["id"]}).json()["status"] == "FILLED"
    client.put(f"/api/broker/plans/{plan['id']}/emotions", json={"during": "anxious"})
    client.post("/api/broker/orders", json={"symbol": "TCS", "side": "SELL", "quantity": 1, "exit_reason": "time_stop"})
    client.put(f"/api/broker/plans/{plan['id']}/emotions", json={"after": "frustrated"})
    j = client.get("/api/broker/journal").json()
    row = j["entries"][0]
    assert row["plan_id"] == plan["id"] and row["status"] == "closed" and row["exit_reason"] == "time_stop"
    assert row["emotions"] == {"before": "calm", "during": "anxious", "after": "frustrated", "note": ""}
    assert j["emotions"][0] == "calm" and j["fingerprint"]["logged"] == 1 and not j["fingerprint"]["meaningful"]
    skip = client.post("/api/broker/plans", json={"symbol": "INFY", "entry": 100, "stop": 98, "targets": [{"price": 106, "close_pct": 100}]}).json()
    assert client.delete(f"/api/broker/plans/{skip['id']}").json()["status"] == "cancelled"
    assert skip["id"] not in {e["plan_id"] for e in client.get("/api/broker/journal").json()["entries"]}  # never traded
    p = client.post("/api/broker/psychology", json={}).json()
    assert p["guard"]["blocked"] is False and p["log"][0]["record"]["status"] == "cancelled"
    t = client.get("/api/risk/three-traders").json()
    assert [x["name"] for x in t["traders"]] == ["Fearful", "Greedy", "Planned"]
    names = {s["name"] for s in client.get("/api/risk/params").json()}
    assert {"pause_after_losses", "big_win_r", "after_big_win", "max_new_trades_day"} <= names
