"""Revenge trading and tilt (video 23)."""
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.broker.demo import DemoBroker
from app.core.models import OrderRequest, Quote, Side
from app.data.base import MarketDataProvider
from app.main import app
from app.risk.gate import RiskGate
from app.risk.management import ManagementRules, TargetLeg, TradePlan
from app.risk.psychology import Emotions
from app.risk.rules import RiskParams
from app.risk.tilt import TriggerRule, doubling_down, revenge_vs_planned

client = TestClient(app)
T0 = datetime(2026, 12, 15, 5, 0, tzinfo=timezone.utc)  # Tuesday 10:30 IST


class _Feed(MarketDataProvider):
    def __init__(self):
        self.px = 100.0

    def history(self, symbol, interval="1d", bars=250):
        return []

    def quote(self, symbol):
        return Quote(symbol=symbol, ltp=self.px, change=0, change_pct=0, ts=T0)


def _plan(sym, **kw):
    base = {"setup_grade": "B", "checklist_done": True}
    return TradePlan(symbol=sym, entry=100, stop=98, targets=[TargetLeg(price=106, close_pct=100)], rules=ManagementRules(), **{**base, **kw})


def _gate(**params):
    feed, now = _Feed(), [T0]
    params = {"pause_after_losses": 0, "max_new_trades_day": 0, "after_big_win": 0, **params}
    g = RiskGate(DemoBroker(feed, 1_000_000), feed, RiskParams(**params), clock=lambda: now[0])
    return g, feed, now


def _buy(g, feed, sym, qty=100, **plan_kw):
    feed.px = 100
    pid = g.create_plan(_plan(sym, **plan_kw)).id
    return pid, g.place_order(OrderRequest(symbol=sym, side=Side.BUY, quantity=qty, plan_id=pid))


def _close(g, feed, sym, px, qty=100, reason="stop"):
    feed.px = px
    return g.place_order(OrderRequest(symbol=sym, side=Side.SELL, quantity=qty, exit_reason=reason))


def test_cooling_off_after_a_loss():
    g, feed, now = _gate(journal_after_loss=0, halve_after_losses=0)
    _buy(g, feed, "A")
    _close(g, feed, "A", 98)
    _, o = _buy(g, feed, "B")
    assert o.status == "REJECTED" and "Cooling off" in o.message and "16:30 IST" not in o.message
    now[0] += timedelta(minutes=61)
    assert _buy(g, feed, "C")[1].status == "FILLED"


def test_journal_sentence_required_after_a_loss():
    g, feed, now = _gate(cooldown_minutes=0, halve_after_losses=0, reentry_minutes=0)
    pid, _ = _buy(g, feed, "A")
    _close(g, feed, "A", 98)
    _, o = _buy(g, feed, "B")
    assert o.status == "REJECTED" and "one sentence" in o.message
    g.set_emotions(pid, Emotions(note="Stopped on a sweep; annoyed but fine."))
    assert _buy(g, feed, "C")[1].status == "FILLED"


def test_half_risk_after_two_losses_until_a_win():
    g, feed, now = _gate(cooldown_minutes=0, journal_after_loss=0, reentry_minutes=0)
    for s in "AB":
        _buy(g, feed, s)
        _close(g, feed, s, 98)
        now[0] += timedelta(days=1)  # across days too
    st = g.tilt()
    assert st.losses_in_a_row == 2 and st.risk_factor == 0.5
    _, o = _buy(g, feed, "C", qty=3000)  # ₹6,000 risk > half of 1R (equity ₹9,99,600 → ₹4,998)
    assert o.status == "REJECTED" and "0.5x" in o.message and "2,499 shares or fewer" in o.message
    _, o = _buy(g, feed, "D", qty=2000)
    assert o.status == "FILLED"
    _close(g, feed, "D", 106, qty=2000, reason="target")
    assert g.tilt().risk_factor == 1.0  # a win restores full size


def test_two_tilt_signs_stop_the_day_and_next_day_is_half_risk():
    g, feed, now = _gate(cooldown_minutes=0, journal_after_loss=0, halve_after_losses=0, reentry_minutes=0)
    # one sign (checklist skipped) is allowed; the second sign (no clear level) stops the day
    assert _buy(g, feed, "A", checklist_done=False)[1].status == "FILLED"
    _, o = _buy(g, feed, "B", setup_grade="D")
    assert o.status == "REJECTED" and "on tilt" in o.message
    now[0] += timedelta(days=1)
    _close(g, feed, "A", 101, reason="target")  # yesterday's tilt day has a closed trade before today
    now[0] += timedelta(days=1)
    st = g.tilt()
    assert not st.recovery_day  # the day before today had no tilt stop (the stop was two days back)
    g2, feed2, now2 = _gate(cooldown_minutes=0, journal_after_loss=0, halve_after_losses=0, reentry_minutes=0)
    _buy(g2, feed2, "A", checklist_done=False)
    _close(g2, feed2, "A", 99, reason="stop")
    _buy(g2, feed2, "B", setup_grade="C")  # refused: tilt stop today
    now2[0] += timedelta(days=1)
    st = g2.tilt()
    assert st.recovery_day and st.risk_factor == 0.5 and "recovery day" in st.risk_reasons[0]


def test_manual_signs_and_money_talk_count():
    g, feed, now = _gate(cooldown_minutes=0, journal_after_loss=0, halve_after_losses=0, reentry_minutes=0)
    pid, _ = _buy(g, feed, "A")
    g.set_tilt(pid, ["physical_tension", "arguing_with_chart"], None, None)
    st = g.tilt()
    assert st.tilt_score == 2 and st.blocked and "tilt" in st.reason
    g2, feed2, _ = _gate(cooldown_minutes=0, journal_after_loss=0, halve_after_losses=0, reentry_minutes=0)
    _, o = _buy(g2, feed2, "A", note="need to make back ₹30,000 today", checklist_done=False)
    assert o.status == "REJECTED" and "money recovery" in o.message


def test_size_up_and_fast_reentry_after_a_loss_are_signs():
    g, feed, now = _gate(cooldown_minutes=0, journal_after_loss=0, halve_after_losses=0, tilt_stop_signs=3)
    _buy(g, feed, "A", qty=100)
    _close(g, feed, "A", 98)
    pid, o = _buy(g, feed, "B", qty=300)  # 3x the risk, minutes after the loss
    assert o.status == "FILLED" and set(g.records[pid].tilt_auto) == {"size_up_after_loss", "fast_reentry"}


def test_personal_trigger_rule_break():
    g, feed, now = _gate(cooldown_minutes=0, journal_after_loss=0, halve_after_losses=0, reentry_minutes=0)
    pid, _ = _buy(g, feed, "A")
    _close(g, feed, "A", 101, reason="target")
    g.set_tilt(pid, None, ["stopped by a few points"], None)  # the default rule: 1-hour break
    st = g.tilt()
    assert st.blocked and "stopped by a few points" in st.rules_fired[0]
    now[0] += timedelta(minutes=61)
    assert not g.tilt().blocked
    g.trigger_rules = [TriggerRule(trigger="big_win", action="stop_day")]
    _buy(g, feed, "B")
    _close(g, feed, "B", 106, reason="target")
    assert g.tilt().blocked and "done for the day" in g.tilt().reason


def test_doubling_down_math_matches_the_video():
    d = doubling_down(10_000, 1, 2, 4)
    assert [r.loss_amount for r in d.rows] == [100, 200, 400, 800]
    assert d.total_loss == 1_500 and d.drawdown_pct == 15 and d.recovery_needed_pct == pytest.approx(17.65, abs=0.01)
    assert d.normal_drawdown_pct == 4  # ~$400 at 1%
    inr = doubling_down()
    assert inr.total_loss == 150_000


def test_revenge_vs_planned_in_inr():
    rows = {r.approach: r for r in revenge_vs_planned()}
    assert rows["Revenge trade"].day_r == -4 and rows["Revenge trade"].day_rupees == -40_000
    assert rows["Planned trade, wins"].day_r == 2 and rows["Planned trade, loses"].day_r == -2
    assert rows["Revenge trade"].capital > 1_000_000  # 3% on a ₹30 stop: a size delivery can't fund


def test_tilt_api_and_journal_tags():
    client.post("/api/broker/reset")
    t = client.get("/api/broker/tilt").json()
    assert t["status"]["blocked"] is False and len(t["signs"]) == 7 and t["rules"][0]["trigger"] == "stopped by a few points"
    ltp = next(q["ltp"] for q in client.get("/api/watchlist").json() if q["symbol"] == "SBIN")
    plan = client.post("/api/broker/plans", json={"symbol": "SBIN", "entry": ltp, "stop": round(ltp * 0.97, 2),
                                                  "targets": [{"price": round(ltp * 1.09, 2), "close_pct": 100}], "checklist_done": False,
                                                  "setup_grade": "A"}).json()
    assert client.post("/api/broker/orders", json={"symbol": "SBIN", "side": "BUY", "quantity": 1, "plan_id": plan["id"]}).json()["status"] == "FILLED"
    row = client.get("/api/broker/journal").json()["entries"][0]
    assert row["tilt_signs"] == ["checklist_skipped"] and row["suggested_tag"] == "tilt" and row["tag"] is None
    r = client.put(f"/api/broker/plans/{plan['id']}/tilt", json={"tag": "plan", "manual": ["physical_tension"]}).json()
    assert r["tag"] == "plan" and r["tilt_manual"] == ["physical_tension"]
    assert client.put(f"/api/broker/plans/{plan['id']}/tilt", json={"manual": ["angry"]}).status_code == 400
    assert client.get("/api/broker/tilt").json()["status"]["blocked"]  # two signs today now
    assert client.post("/api/risk/doubling", json={}).json()["total_loss"] == 150_000
    assert len(client.get("/api/risk/revenge-vs-planned").json()) == 3
    rules = client.put("/api/broker/trigger-rules", json=[{"trigger": "outside stress", "action": "stop_day", "minutes": 0}]).json()
    assert rules[0]["action"] == "stop_day"
    client.post("/api/broker/reset")
    client.put("/api/broker/trigger-rules", json=[{"trigger": "stopped by a few points", "action": "break", "minutes": 60}])
