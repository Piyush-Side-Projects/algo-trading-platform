"""The live setup (app/picks): profit growth from NSE's files, the lists, the company checks, share counts, exits, and one evening of it."""
from datetime import date, datetime, time, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.backtest.store import BundleStore
from app.broker.base import Fill, Holding
from app.calls.desk import TradeDesk
from app.calls.sizing import KiteBalance
from app.cloud.candles import MemoryCandleStore
from app.cloud.store import MemoryStore, get_store
from app.core.models import Candle, Side
from app.data import nse_eod, upstox
from app.growth import book
from app.jobs.evening import EveningJob, Sources
from app.main import app
from app.picks import company, exits, orders, profits, rules
from app.picks.announce import in_time
from app.picks.themes import trends
from app.risk.gate import RiskGate
from tests.test_backtest import weekdays
from tests.test_desk import _Feed, _Kite

IST = timezone(timedelta(hours=5, minutes=30))
TODAY = date(2026, 12, 23)
DAYS = [d for d in weekdays(700) if d <= TODAY][-300:]
GOOD = {k: {"ok": True, "text": k} for k in company.FROM_RESULTS}
CLEAN = {k: {"ok": True, "as_of": "2026-09-30", "text": k} for k in ("auditor", "pledge")}


def bars(closes, days=DAYS, volume=200_000):
    return [Candle(ts=datetime.combine(d, time(9, 15), IST), open=c, high=c * 1.005, low=c * 0.995, close=c, volume=volume) for d, c in zip(days[-len(closes):], closes)]


# Up 40% over the year, at its high, and resting close to its 50-day average.
STRONG = [500.0] * 100 + [500 + i * 1.5 for i in range(160)] + [740.0] * 40
FLAT = [500.0] * 300


# ---------- the numbers ----------

def report(news=(), caps=None):
    return lambda d: nse_eod.DayReport(caps or {"AAA": 10_000.0}, list(news) if d == TODAY else [])


def pe(now=40.0, half=50.0, year=60.0):
    return lambda d: {"AAA": now if (ago := (TODAY - d).days) < 100 else half if ago < 300 else year}


def test_growth_is_value_over_pe_against_the_older_files():
    news = [("AAA", "AAA Ltd has informed the Exchange regarding receipt of order worth Rs 900 crore"), ("AAA", "Board Meeting Intimation for issue of bonus shares")]
    b = profits.read(TODAY, report(news), pe())
    assert b["as_of"] == TODAY.isoformat() and b["stocks"]["AAA"] == [10_000.0, 40.0, 0.5, 0.25]
    assert "AAA" in b["news"][TODAY.isoformat()] and b["notices"] == {"AAA": "bonus shares"}
    assert rules.growing(b["stocks"]["AAA"])
    for n in ([4_999, 40, .5, .25], [60_000, 40, .5, .25], [10_000, 40, .25, .25], [10_000, 40, .5, .1], [10_000, 40, 6, .5], [10_000, 40, None, .5]):
        assert not rules.growing(n)
    # yesterday's news stays, the older files of a holiday are looked for on the days before
    later = profits.read(TODAY + timedelta(days=1), lambda d: report()(d) if d != TODAY + timedelta(days=1) else (_ for _ in ()).throw(nse_eod.NotPublished("x")), pe(), b)
    assert later["as_of"] == TODAY.isoformat()
    assert profits.fresh(b, TODAY + timedelta(days=10)) and not profits.fresh(b, TODAY + timedelta(days=11))


def test_price_says_strong_and_a_reason_to_buy_now():
    n = [10_000, 40, .5, .25]
    near = rules.read_price(n, bars(STRONG), None)
    assert near["strong"] and near["why"]["kind"] == "price" and 0 <= near["over"] <= rules.CLOSE_BY
    ran = rules.read_price(n, bars(STRONG[1:] + [900.0]), None)
    assert ran["strong"] and ran["why"] is None
    assert rules.read_price(n, bars(STRONG[1:] + [900.0]), ("2026-12-22", "It won an order"))["why"]["text"] == "It won an order"
    assert not rules.read_price(n, bars(FLAT), None)["strong"]
    assert rules.read_price(n, bars(STRONG, volume=50_000), None) is None  # ₹3.7 crore a day
    young = rules.read_price(n, bars([500.0] * 60), None)
    assert young["six"] is None and not young["strong"]


# ---------- the lists ----------

def row(sym="AAA", closes=STRONG, news=None):
    c = bars(closes)
    return {"symbol": sym, "isin": f"INE{sym}", "close": c[-1].close, "day": TODAY.isoformat(), "theme": "Defence", "pick": rules.read_price([10_000, 40, .5, .25], c, news)}


def answered(results=GOOD, filed=CLEAN, sym="AAA"):
    s = MemoryStore()
    if results:
        book.save(s, company.FIGURES, sym, {"checks": results, "read": "2026-12-23", "reading": company.READING, "quarter": "2026-09-30"})
    if filed:
        book.save(s, book.FILED, sym, {"checks": filed, "seen": ""})
    return s


def test_a_stored_row_without_its_empty_fields_is_still_read():
    s = answered()
    s.save_scan("2026-12-23", [row(closes=[500.0] * 60), row("BBB", STRONG[1:] + [900.0])], {})
    assert [r["list"] for r in rules.sort_out(s.latest_scan()[1], company.Answers(s))] == ["radar", "universe"]
    s.save_scan("2026-12-24", [{"symbol": "OLD", "isin": "X", "list": "opportunity", "buy": {}}], {})  # saved by the breakout setup
    assert rules.sort_out(s.latest_scan()[1], company.Answers(s)) == []


def place(store, r=None):
    return rules.sort_out([r or row()], company.Answers(store))[0]


def test_a_buy_needs_every_check_answered():
    r = place(answered())
    assert r["list"] == "opportunity" and r["open"] == 0 and "50-day average" in r["reason"]
    # order news alone never makes a buy: the price has to be strong and the company checked
    order = (TODAY.isoformat(), "It won an order")
    assert place(answered(), row(closes=FLAT, news=order))["list"] == "radar"
    assert place(answered(filed=None), row(news=order))["list"] == "radar"
    # an open check is not a pass
    r = place(answered(filed=None))
    assert r["list"] == "radar" and r["ready"] and r["open"] == 2 and "No buy before that" in r["reason"]
    assert [c["ok"] for c in r["company"] if c["key"] in ("auditor", "pledge")] == [None, None]
    assert place(answered(results=None))["list"] == "universe"  # results not read
    failed = place(answered(results={**GOOD, "growth": {"ok": False, "text": "Sep 2026 quarter: sales +2%"}}))
    assert failed["list"] == "universe" and failed["reason"] == "Sep 2026 quarter: sales +2%."


def test_a_tick_answers_an_open_check_but_never_a_failed_one():
    s = answered(filed=None)
    for key in ("auditor", "pledge"):
        company.tick(s, "AAA", key, True)
    r = place(s)
    assert r["list"] == "opportunity" and next(c for c in r["company"] if c["key"] == "pledge")["by"] == "you"
    book.save(s, book.FILED, "AAA", {"checks": {"pledge": {"ok": False, "as_of": "2026-12-31", "text": "Pledged"}}, "seen": "x"})
    assert place(s)["list"] == "universe"
    company.tick(s, "AAA", "auditor", False)
    assert next(c for c in place(s)["company"] if c["key"] == "auditor")["ok"] is None


def test_a_very_high_pledge_at_nse_fails_whatever_was_said_before():
    s = answered(filed=CLEAN)
    assert place(s)["list"] == "opportunity"
    company.save_pledged(s, {"AAA"}, "2026-12-24")
    company.tick(s, "AAA", "pledge", True)
    r = place(s)
    assert r["list"] == "universe" and "very high pledge on 24 Dec 2026" in r["reason"]
    company.save_pledged(s, {"BBB"}, "2026-12-28")
    assert place(s)["list"] == "opportunity"


def test_bad_news_holds_a_buy_until_it_is_read():
    s = answered()
    book.add_news(s, {"symbol": "AAA", "at": "2026-12-23T10:00:00+05:30", "level": "serious", "kind": "auditor", "title": "The auditor resigned", "text": ""}, "k")
    r = place(s)
    assert r["list"] == "radar" and "The auditor resigned" in r["reason"]


def test_results_are_read_once_a_week_and_after_a_filing(monkeypatch):
    s, now = MemoryStore(), datetime(2026, 12, 23, 21, tzinfo=IST)
    seen = []
    monkeypatch.setattr(company, "figures", lambda isin, *a: seen.append(isin) or {"checks": GOOD, "quarter": "2026-09-30", "reading": company.READING, "read": now.astimezone(timezone.utc).isoformat()})
    rows = [row("BBB", FLAT), row("AAA")]
    assert company.refresh(s, rows, None, now) == {"read": 2, "failed": 0, "left": 0} and seen == ["INEAAA", "INEBBB"]  # the strong one first
    assert company.refresh(s, rows, None, now + timedelta(days=2))["read"] == 0
    book.save(s, book.STATE, "DUE#AAA", {"since": "2027-01-20"})  # the December results were filed
    assert company.refresh(s, rows, None, now + timedelta(days=2))["read"] == 1
    assert company.refresh(s, rows, None, now + timedelta(days=8))["read"] == 2

    def down(*a):
        raise upstox.UpstoxError("503")
    monkeypatch.setattr(company, "figures", down)
    assert company.refresh(MemoryStore(), rows, None, now) == {"read": 0, "failed": 2, "left": 2}


# ---------- share counts ----------

EVENING, MORNING = datetime(2026, 12, 23, 19, tzinfo=IST), datetime(2026, 12, 24, 9, 16, tzinfo=IST)


def buy(sym, close, theme="", **kw):
    return {"symbol": sym, "isin": sym, "close": close, "day": TODAY.isoformat(), "list": "opportunity", "theme": theme, **kw}


def size(rows, bal=KiteBalance(1_000_000, 1_000_000), start="2026-12-24", peak=1_000_000, now=EVENING, gate=None, **kw):
    return {o.symbol: o for o in orders.plan(rows, gate or RiskGate(None), bal, now, {"start": start, "peak": peak}, **kw)}


def test_half_a_place_in_the_first_three_months_and_a_full_one_after():
    o = size([buy("A", 740.0)])["A"]
    assert (o.state, o.shares, o.amount, o.stop, o.session) == ("buy", 67, 49_580.0, 592.0, "2026-12-24") and o.risk == pytest.approx(67 * 148)
    assert size([buy("A", 740.0)], start="2026-09-01")["A"].shares == 135
    small = size([buy("A", 6_000.0)], KiteBalance(100_000, 100_000), peak=100_000)["A"]
    assert small.state == "no_money" and "₹5,000" in small.why
    n = size([buy("N", 100.0, notice="bonus shares")])["N"]
    assert (n.model, n.shares, n.stop, n.target) == ("notice", 100, 95.0, 108.0)
    assert size([buy("A", 740.0)], None)["A"].state == "login"


def test_what_keeps_a_buy_from_being_placed():
    same = [buy(s, 100.0, "Defence") for s in "ABCD"]
    g = RiskGate(None)
    g.params = g.params.model_copy(update={"max_new_trades_day": 0})
    got = size(same, gate=g)
    assert [o.state for o in got.values()] == ["buy", "buy", "buy", "theme"]
    assert [o.state for o in size(same).values()][3] in ("theme", "spare")
    assert [o.state for o in size([buy(f"S{n}", 100.0) for n in range(12)], gate=g).values()].count("full") == 2
    assert size([buy("A", 740.0)], KiteBalance(850_000, 850_000))["A"].state == "paused" and size([buy("A", 740.0)], KiteBalance(851_000, 851_000))["A"].state == "buy"
    assert size([buy("A", 740.0)], KiteBalance(1e6, 1e6, {"A"}))["A"].state == "held"
    assert size([buy("A", 740.0)], now=MORNING, live={"A": 780.0})["A"].state == "skip"
    assert size([buy("A", 740.0)], now=MORNING.replace(hour=16))["A"].state == "over"


def test_the_peak_only_moves_up_until_he_restarts_it():
    s = MemoryStore()
    assert company.account(s, 100_000, TODAY) == {"start": "2026-12-23", "peak": 100_000}
    assert company.account(s, 80_000, TODAY + timedelta(days=9)) == {"start": "2026-12-23", "peak": 100_000}
    company.restart_peak(s, 80_000)
    assert company.account(s, 81_000)["peak"] == 81_000


# ---------- the exits ----------

def managed(after, model="strong", half=0.2, price=500.0):
    days = weekdays(400)[-100:]
    c = bars(after, days[:len(after)])
    return exits.manage(exits.plan_for("A", price, model).model_copy(update={"id": "p"}), c, days[0], 10, 10, price, c[-1].close, half)


def test_every_way_out():
    assert managed([500, 520]).action == "hold"
    assert managed([500, 390]).exit_reason == "stop"
    c = managed([500, 800, 590])
    assert c.exit_reason == "trail" and "at the next open" in c.headline and c.action == "exit"
    assert managed([500, 800, 610]).action == "hold"
    assert managed([500] * 59).action == "hold" and managed([500] * 60).exit_reason == "time_stop"
    assert managed([540] * 70).action == "hold"
    assert managed([500, 520], half=-0.05).exit_reason == "results" and managed([500, 520], half=None).action == "hold"
    assert managed([500, 800, 590, 900]).exit_reason == "trail"  # it stands until the shares are sold


def test_a_bonus_after_the_buy_moves_the_stop_with_the_price():
    c = managed([250, 260], price=500.0)  # history was adjusted 1:1
    assert c.action == "hold" and c.stop == pytest.approx(200, abs=1)


def test_a_notice_ends_on_the_fifth_session():
    assert managed([500, 505], "notice").target == 540
    assert managed([500, 545], "notice").exit_reason == "target" and managed([500, 470], "notice").exit_reason == "stop"
    assert managed([500] * 3, "notice").action == "hold"
    c = managed([500] * 4, "notice")
    assert c.exit_reason == "time_stop" and "at the next open" in c.headline


# ---------- the desk ----------

def test_a_buy_on_a_call_gets_the_plan_of_the_setup():
    bought = datetime(2026, 12, 24, 9, 16, tzinfo=IST)
    for call, scan, model in ((True, [], "strong"), (False, [row()], "strong"), (False, [], None)):
        store, kite = MemoryStore(), _Kite()
        kite.holdings = lambda: []
        store.save_scan(TODAY.isoformat(), scan, {})
        if call:
            store.add_call({"symbol": "AAA", "model": "strong", "as_of": TODAY.isoformat(), "entry": 740.0, "stop": 592.0})
        d = TradeDesk(kite, RiskGate(_Feed(), clock=lambda: bought), lambda s: SimpleNamespace(candles=bars(STRONG)), store, history=lambda s: bars(STRONG), half_year=lambda s: 0.2)
        kite.fills.append(Fill(trade_id="b", order_id="o", symbol="AAA", side=Side.BUY, quantity=5, price=750.0, filled_at=bought))
        plan = d.gate.plans.get(d.sync().booked[0].plan_id)
        assert (plan.entry_model if plan else None) == model
        if model:
            assert plan.stop == 600.0
            c = d.calls()[0]
            assert c.rule == "strong" and c.action == "hold" and d.evening_calls() == [c]


def test_a_buy_missed_without_a_login_gets_it_too():
    store, kite = MemoryStore(), _Kite()
    store.add_call({"symbol": "AAA", "model": "strong", "as_of": "2026-12-01", "entry": 740.0, "stop": 592.0})
    kite.holdings = lambda: [Holding(symbol="AAA", quantity=5, average_price=745.0, last_price=750, pnl=0)]
    d = TradeDesk(kite, RiskGate(_Feed()), None, store, history=lambda s: bars(STRONG))
    d.sync()
    assert d.gate.open_plan_for("AAA").entry_model == "strong"


# ---------- one evening ----------

def evening(monkeypatch, store, news=(), size=True, held=()):
    stocks = {"AAA": STRONG, "BBB": FLAT, "CCC": STRONG, "GIFT": FLAT}
    saved = MemoryCandleStore()
    for s, c in stocks.items():
        saved.save(f"INE{s}", "1d", bars(c)[:-1])
    for name in ("BACKFILL_BELOW", "HISTORY_TARGET"):
        monkeypatch.setattr(f"app.jobs.evening.{name}", 0)
    caps = {s: 10_000.0 for s in stocks}
    src = Sources(bhavcopy=lambda d: {s: nse_eod.BhavRow(s, f"INE{s}", "EQ", bars(c)[-1], 1e9) for s, c in stocks.items()}, history=lambda *a: [],
                  index_list=lambda: [{"symbol": "BBB", "isin": "INEBBB", "name": "B", "sector": "IT"}], surveillance=set, pledged=set, results=lambda names=None: {}, fo_ban=lambda d: set(),
                  index_close=lambda d: bars([24_000.0])[0], kite_master=dict, upstox_master=dict, companies=dict,
                  day_report=lambda d: nse_eod.DayReport(caps, list(news) if d == TODAY else []),
                  pe=lambda d: {s: 40.0 if (ago := (TODAY - d).days) < 100 or s == "GIFT" else 50.0 if ago < 300 else 60.0 for s in stocks})
    plan = lambda rows: orders.plan(rows, RiskGate(None), KiteBalance(1e6, 1e6), EVENING, company.account(store, 1e6, TODAY))
    return EveningJob(store, saved, today=TODAY, sources=src, bundles=BundleStore(), orders=plan if size else None, held=lambda: list(held)).run()


def test_an_evening_of_the_setup(monkeypatch):
    store = answered()
    book.save(store, company.FIGURES, "CCC", {"checks": GOOD, "reading": company.READING})
    out = evening(monkeypatch, store, [("GIFT", "Board Meeting Intimation for issue of bonus shares")])
    rows = {r["symbol"]: r for r in store.latest_scan()[1]}
    # none of them has to be in the index: only BBB is
    assert {s: r["list"] for s, r in rows.items()} == {"AAA": "opportunity", "BBB": "universe", "CCC": "radar", "GIFT": "opportunity"}
    assert out["counts"] == {"opportunity": 2, "radar": 1, "universe": 1, "own": 0}
    assert {c["symbol"]: c["model"] for c in store.calls()} == {"AAA": "strong", "GIFT": "notice"}
    assert rows["AAA"]["phase"] and "theme_trend" not in rows["AAA"]  # no theme of its own
    said = {a["symbol"]: a for a in store.alerts() if a["kind"] == "opportunity"}
    assert said["AAA"]["title"].startswith("Buy ₹49,580 of AAA") and "₹592.00" in said["AAA"]["body"] and "Wrong if" in said["AAA"]["body"]
    assert "₹540.00" in said["GIFT"]["body"]
    waits = next(a for a in store.alerts() if a["kind"] == "pick_check")
    assert waits["symbol"] == "CCC" and "2 open checks" in waits["title"]
    n = len(store.alerts())
    evening(monkeypatch, store, [("GIFT", "Board Meeting Intimation for issue of bonus shares")])
    assert len(store.alerts()) == n and len(store.calls()) == 2  # a retry adds nothing


def test_a_theme_is_read_from_its_companies():
    n = lambda pe, year: [10_000, pe, year, .2]
    stocks = {"TITAN": n(60, .3), "SENCO": n(20, .1), "SKYGOLD": n(40, .5), "GOLDIAM": n(30, None), "ABB": n(50, .4), "X1": n(10, .3), "X2": n(20, .3), "X3": n(30, .3)}
    out = trends(stocks, {"X1": "Textiles", "X2": "Textiles", "X3": "Textiles"}, {"TITAN": .1, "SENCO": -.2, "SKYGOLD": .3, "X1": .5})
    assert out == {"Jewellers": {"companies": 3, "growing": 2, "pe": 40, "six": .1}, "Textiles": {"companies": 3, "growing": 3, "pe": 20, "six": None}}


def test_an_evening_without_kite_or_company_values(monkeypatch):
    store = answered()
    evening(monkeypatch, store, size=False)
    assert "how much to buy" in next(a["body"] for a in store.alerts() if a["kind"] == "opportunity")
    held = answered()
    evening(monkeypatch, held, held=["AAA"])
    assert not [a for a in held.alerts() if a["kind"] == "opportunity"]


def test_a_tick_in_the_app_makes_the_call(monkeypatch):
    store = answered(filed={"auditor": CLEAN["auditor"]})
    evening(monkeypatch, store)
    assert store.calls() == []
    monkeypatch.setattr("app.api.cloud_routes.in_time", lambda *a: True)
    app.dependency_overrides[get_store] = lambda: store
    try:
        c = TestClient(app)
        assert c.put("/api/scan/AAA/check", json={"key": "size", "on": True}).status_code == 400
        r = c.put("/api/scan/AAA/check", json={"key": "pledge", "on": True}).json()
        assert next(x for x in r["rows"] if x["symbol"] == "AAA")["list"] == "opportunity" and [x["symbol"] for x in store.calls()] == ["AAA"]
        assert c.get("/api/scan?list_=radar").json()["rows"] == []
    finally:
        app.dependency_overrides.clear()


def test_calls_are_for_the_next_open_only():
    assert in_time("2026-12-24", datetime(2026, 12, 28, 9, 0, tzinfo=IST)) and not in_time("2026-12-24", datetime(2026, 12, 28, 9, 20, tzinfo=IST))
