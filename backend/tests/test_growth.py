"""The Multibagger list: figures -> checks, the screen, company filings, the evening price check and the slower sell rule."""
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.broker.base import Fill, Holding
from app.calls import breakout
from app.calls.desk import TradeDesk
from app.cloud.store import MemoryStore, get_store
from app.core.models import Candle, Side
from app.data import nse_eod, upstox
from app.data.nse_eod import BhavRow
from app.growth import book, daily, figures, hold, news
from app.growth.screen import Screen, next_season, season
from app.main import app
from app.market_calendar import is_trading_day
from app.risk.gate import RiskGate
from tests.test_desk import _Feed, _Kite, _swing_chart

IST = timezone(timedelta(hours=5, minutes=30))
NOW = datetime(2026, 12, 24, 14, 0, tzinfo=IST)


def hist(values, periods):
    return [{"value": v, "period": p} for v, p in zip(values, periods)]


YEARS = ["Mar 2026", "Mar 2025", "Mar 2024", "Mar 2023"]  # Upstox sends the newest first
QUARTERS = ["Sep 2026", "Jun 2026", "Mar 2026", "Dec 2025", "Sep 2025"]


def upstox_of(sales=(800, 600, 450, 350), profit=(100, 70, 45, 30), cash=(110, 60, 40, 20), promoters=(55.0, 55.0, 55.0, 55.0), quarters=((260, 200), (35, 25)),
              sector="Auto Ancillaries", other=5, consolidated=True):
    def get(isin, what, **p):
        if what == "income-statement":
            if p["type"] == "consolidated" and not consolidated:
                return {"income_statement": []}
            if p["time_period"] == "quarterly":
                rows = [[now, 1, 1, 1, old] for now, old in quarters]
                return {"income_statement": [{"category": k, "history": hist(v, QUARTERS)} for k, v in zip(("revenue", "net_profit"), rows)]}
            return {"income_statement": [{"category": "revenue", "history": hist(sales, YEARS)}, {"category": "net_profit", "history": hist(profit, YEARS)}],
                    "full_statement": [{"particular": k, "history": hist([v], YEARS)} for k, v in
                                       (("Profit After Tax", profit[0]), ("EPS - Basic", "20.0"), ("Profit Before Tax", profit[0] * 1.3), ("Other Income", other))]}
        if what == "cash-flow":
            return {"cash_flow": [{"category": "operating", "history": hist(cash, YEARS)}]}
        if what == "key-ratios":
            return [{"name": "ROCE", "company_value": "24.5%", "sector_value": "15"}, {"name": "P/E", "company_value": 25.0, "sector_value": 30}]
        if what == "share-holdings":
            return [{"category": "promoters", "history": hist(promoters, ["Sep 2026", "Jun 2026", "Mar 2026", "Dec 2025"])}]
        if what == "profile":
            return {"sector": sector}
        raise AssertionError(what)
    return get


def read(price=500.0, **kw):
    return figures.Company("INE1", price, upstox_of(**kw), today=NOW.date()).read()


def failed(f):
    return {c["key"] for c in f["checks"] if c["ok"] is False}


# ---------- figures ----------

def test_a_good_company_passes_every_check():
    f = read()
    assert f["passed"] and {c["ok"] for c in f["checks"]} == {True}
    assert f["market_cap"] == 2500 and f["quarter"] == "2026-09-01" and round(f["quarter_sales"]) == 30  # 100 / 20 = 5 crore shares x 500


@pytest.mark.parametrize("change, key", [
    (dict(cash=(20, 20, 15, 10)), "cash"), (dict(cash=(-5, 200, 100, 10)), "cash"), (dict(sales=(500, 450, 400, 350)), "sales"),
    (dict(profit=(60, 50, 40, 30)), "profit"), (dict(promoters=(52.0, 53, 54, 55)), "promoters"), (dict(quarters=((210, 200), (35, 25))), "quarter"),
    (dict(sector="Private Banks"), "lender"), (dict(price=100.0), "size")])
def test_one_trap_fails_the_company(change, key):
    f = read(**change)
    assert not f["passed"] and key in failed(f)


def test_a_closer_look_warns_but_never_leaves_a_company_out():
    for change, key in ((dict(other=60), "other_income"), (dict(cash=(60, 10, 10, 10)), "cash_years"), (dict(promoters=(52.0, 52.5, 53.2, 54)), "promoters_year")):
        f = read(**change)
        assert key in failed(f) and next(c for c in f["checks"] if c["key"] == key)["trap"]
        assert f["passed"]


def test_missing_figures_are_not_known_never_a_pass():
    f = read(profit=(100, 70, 45, -5))  # a loss three years ago: growth means nothing
    assert not f["passed"] and next(c for c in f["checks"] if c["key"] == "profit")["ok"] is None
    f = figures.Company("INE1", 500.0, lambda *a, **k: None, today=NOW.date()).read()
    assert not f["passed"] and all(c["ok"] is None for c in f["checks"])
    assert read(consolidated=False)["passed"]  # no subsidiaries: its own accounts are read


def older(get, kind, back):
    """The same answers, with every date of one kind of accounts `back` years earlier."""
    def shift(v):
        if isinstance(v, dict):
            return {k: f"{x[:4]}{int(x[4:]) - back}" if k == "period" else shift(x) for k, x in v.items()}
        return [shift(x) for x in v] if isinstance(v, list) else v
    return lambda isin, what, **p: shift(get(isin, what, **p)) if p.get("type") == kind else get(isin, what, **p)


def test_accounts_that_end_years_ago_are_not_used():
    day = date(2026, 12, 24)
    now = lambda get: figures.Company("INE1", 500.0, get, today=day).read()
    weak = upstox_of(sales=(500, 450, 400, 350))
    good_then = older(upstox_of(), "consolidated", 4)
    f = now(lambda i, w, **p: (good_then if p.get("type") == "consolidated" else weak)(i, w, **p))
    assert not f["passed"] and "sales" in failed(f) and f["year"] == "2026-03-01"  # its own accounts of today decide
    f = now(older(good_then, "standalone", 4))
    assert not f["passed"] and f["year"] is None and f["quarter"] is None


def test_a_quarter_without_its_year_ago_is_compared_since_the_yearly_results():
    def four(quarters):
        get = upstox_of()
        return lambda i, w, **p: {"income_statement": [{"category": k, "history": hist(v, QUARTERS[:4])} for k, v in zip(("revenue", "net_profit"), quarters)]} \
            if p.get("time_period") == "quarterly" else get(i, w, **p)
    read = lambda q: figures.Company("INE1", 500.0, four(q), today=date(2026, 12, 24)).read()
    # last year 800 and 100, of which October to March 420 and 52: April to September had 380 and 48
    good, bad = read([[250, 240, 220, 200], [35, 30, 27, 25]]), read([[250, 240, 220, 200], [15, 10, 27, 25]])
    assert good["passed"] and round(good["quarter_sales"]) == 29 and round(good["quarter_profit"]) == 35
    assert failed(bad) == {"quarter"} and "since the last yearly results" in bad["checks"][-1]["text"]
    get = upstox_of()
    none = figures.Company("INE1", 500.0, lambda i, w, **p: {} if p.get("time_period") == "quarterly" else get(i, w, **p), today=date(2026, 12, 24)).read()
    assert not none["passed"]


def test_strict_reading_stops_at_the_first_failure():
    asked = []
    get = upstox_of(sales=(500, 450, 400, 350))
    figures.Company("INE1", 500.0, lambda i, what, **p: asked.append(what) or get(i, what, **p), strict=True, today=NOW.date()).read()
    assert asked == ["income-statement"]


def test_stalled_needs_two_slow_quarters():
    assert figures.stalled({"2026-06-01": [8, 40], "2026-09-01": [5, 30]})
    assert not figures.stalled({"2026-06-01": [8, 40], "2026-09-01": [30, 5]})
    assert not figures.stalled({"2026-09-01": [5, 5]})


# ---------- screen ----------

def test_seasons():
    assert season(date(2026, 12, 24)) == date(2026, 12, 19) and season(date(2026, 12, 26)) == date(2026, 12, 26)
    assert next_season(date(2026, 12, 24)) == date(2026, 12, 26) and next_season(date(2026, 12, 26)) == date(2027, 1, 2)


def bhav(symbols, price=500.0, turnover=9e7, series="EQ", day=date(2026, 12, 23)):
    c = Candle(ts=nse_eod.day_start(day), open=price, high=price, low=price, close=price, volume=1000)
    return {s: BhavRow(s, f"INE{s}", series, c, turnover) for s in symbols}


def test_screen_goes_on_where_it_stopped_and_finds_the_good_one():
    store, good, bad = MemoryStore(), upstox_of(), upstox_of(cash=(20, 20, 15, 10))
    files = {**bhav(["AAA", "BAD", "ZZZ"]), **bhav(["THIN"], turnover=1e6), **bhav(["RESTRICTED"], series="BE")}
    get = lambda isin, *a, **k: (bad if isin == "INEBAD" else good)(isin, *a, **k)
    first = Screen(store, NOW, get=get, bhavcopy=lambda d: files, requests=8).run()
    assert first["left"] == 2 and first["found"] == 1 and "next run" in first["note"]
    last = Screen(store, NOW, get=get, bhavcopy=lambda d: files).run()
    assert last["left"] == 0 and (last["total"], last["found"], last["new"]) == (3, 2, 2)
    # kept apart: not followed and no prices loaded until he adds them
    assert book.get(store, "AAA")["stage"] == "found" and not book.get(store, "BAD") and "AAA" not in book.followed(store) and "AAA" not in store.extras()
    assert [a["kind"] for a in store.alerts()] == ["growth_screen"]
    assert "skipped" in Screen(store, NOW, get=get, bhavcopy=lambda d: files).run()  # once a week
    # a later week AAA fails: its own find is dropped with the reason, one he approved stays
    book.change(store, "ZZZ", stage="watching")
    Screen(store, datetime(2027, 2, 17, 12, tzinfo=IST), get=bad, bhavcopy=lambda d: files).run()
    assert book.get(store, "AAA")["stage"] == "dropped" and "cash" in book.get(store, "AAA")["note"] and book.get(store, "ZZZ")["stage"] == "watching"


def test_what_was_dropped_comes_back_only_with_newer_results():
    store, files = MemoryStore(), lambda d: bhav(["REV", "HIS", "AUTO"])
    for s, by in (("REV", "review"), ("HIS", "you"), ("AUTO", "screen")):
        book.add(store, s, by="screen", stage="dropped")
        book.change(store, s, dropped_by=by)
    stages = lambda: {s: book.get(store, s)["stage"] for s in ("REV", "HIS", "AUTO")}
    out = Screen(store, NOW, get=upstox_of(), bhavcopy=files).run()
    assert stages() == {"REV": "dropped", "HIS": "dropped", "AUTO": "found"} and out["new"] == 0 and not store.alerts()
    f = {**read(), "quarter": "2026-12-01"}
    assert Screen._back(book.get(store, "REV"), f) and not Screen._back(book.get(store, "HIS"), f)


def test_screen_stops_when_upstox_refuses_and_keeps_its_place():
    def refuse(*a, **k):
        raise upstox.UpstoxError("HTTP Error 403: no")
    store = MemoryStore()
    out = Screen(store, NOW, get=refuse, bhavcopy=lambda d: bhav(["AAA", "BBB"])).run()
    assert out["left"] == 2 and "403" in out["note"] and not store.alerts()
    assert "skipped" in Screen(store, NOW.replace(hour=18), get=refuse, bhavcopy=lambda d: {}).run()


@pytest.mark.parametrize("held", [False, True, None])
def test_new_results_are_read_when_they_show_up(held):
    store = MemoryStore()
    store.save_instrument("INEBHARATSE", symbol="BHARATSE")
    files = lambda d: bhav(["BHARATSE"])
    assert Screen(store, NOW, get=upstox_of(), bhavcopy=files).refresh() == []  # first figures: no news in them
    assert book.by_symbol(store, book.FIGURES)["BHARATSE"]["passed"]
    book.save(store, book.STATE, "DUE#BHARATSE", {"since": "2027-02-10"})
    later = datetime(2027, 2, 11, 12, tzinfo=IST)
    assert Screen(store, later, get=upstox_of(), bhavcopy=files).refresh() == []  # Upstox still has the old quarter
    store.save_instrument("INEBHARATSE", symbol="BHARATSE")
    get = upstox_of(quarters=((205, 200), (26, 25)))
    newer = lambda i, w, **p: {"income_statement": [{**r, "history": [{**h, "period": {"Sep 2026": "Dec 2026", "Sep 2025": "Dec 2025"}.get(h["period"], "TTM")} for h in r["history"]]}
                                                     for r in get(i, w, **p)["income_statement"]]} if p.get("time_period") == "quarterly" else get(i, w, **p)
    assert Screen(store, later + timedelta(days=1), get=newer, bhavcopy=files).refresh(held={True: ["BHARATSE"], False: [], None: None}[held]) == ["BHARATSE"]
    a = store.alerts()[0]
    assert a["kind"] == "growth_results" and ("no longer passes" if held is not False else "moved off your list") in a["title"]
    row = book.get(store, "BHARATSE")
    assert row["stage"] == ("watching" if held is not False else "dropped") and (held is not False or "sales +2%" in row["note"] and row["out_quarter"] == "2026-12-01")


def test_only_weak_results_move_a_stock_out():
    assert figures.weakened(read()) is None and figures.weakened(read(quarters=((224, 200), (28, 25)))) is None  # slower, not gone
    assert "profit +4%" in figures.weakened(read(quarters=((260, 200), (26, 25))))
    assert figures.weakened(read(price=100.0)) is None and figures.weakened(read(price=9000.0)) is None  # the price is no reason
    assert "cash went out" in figures.weakened(read(cash=(-5, 200, 100, 10)))


def test_the_year_ago_quarter_comes_from_what_was_read_before():
    get, day = upstox_of(quarters=((260, 200), (35, 25))), date(2026, 12, 24)
    four = lambda i, w, **p: {"income_statement": [{**r, "history": r["history"][:4]} for r in get(i, w, **p)["income_statement"]]} if p.get("time_period") == "quarterly" else get(i, w, **p)
    f = figures.Company("INE1", 500.0, four, today=day, known={"2025-09-01": [200, 25]}).read()
    assert round(f["quarter_sales"]) == 30 and round(f["quarter_profit"]) == 40 and "2025-09-01" in f["raw"]


def test_the_last_quarter_of_a_year_is_judged_by_the_whole_year():
    d = lambda y, m: date(y, m, 1)
    q = [(d(2026, 6), 100), (d(2026, 9), 110), (d(2026, 12), 120), (d(2027, 3), 130)]
    assert round(figures.since_year_end(q, [(d(2026, 3), 400), (d(2027, 3), 460)])) == 15


# ---------- news ----------

@pytest.mark.parametrize("text, level, kind", [
    ("Appointment of Auditor. Resignation of Statutory Auditor of the Company", "serious", "auditor"),
    ("The Company has informed about resignation of Mr X as Chief Financial Officer", "serious", "boss"),
    ("Show cause notice received from SEBI", "serious", "sebi"),
    ("Search and seizure operation at the registered office", "serious", "raid"),
    ("CRISIL has downgraded the rating to BBB", "serious", "rating"),
    ("Default in payment of interest on debentures", "serious", "default"),
    ("NCLT has admitted the petition for corporate insolvency", "serious", "insolvency"),
    ("Fire at the Pune plant of the company", "serious", "accident"),
    ("Bagging/Receiving of orders/contracts. Received an order worth Rs. 120 crore", "good", "order"),
    ("Commencement of commercial production at the new unit", "good", "capacity"),
    ("Bagging/Receiving of orders/contracts. Received an order worth Rs. 2 crore", "minor", "order"),
    ("Action(s) taken or orders passed. GST demand order of Rs 45,000", "minor", "legal"),
    ("Action(s) taken or orders passed. GST demand of Rs 60 crore", "serious", "penalty"),
    ("Change in Directors. Cessation of Secretarial Auditor", "minor", "other"),
    ("Pursuant to Regulation 30 of the SEBI (Listing Obligations and Disclosure Requirements) Regulations, 2015, credit rating reaffirmed", "minor", "other"),
    ("There is no default in payment of interest. Credit rating reaffirmed", "minor", "other"),
])
def test_filings_get_a_level(text, level, kind):
    assert news.classify(text, year_sales=600)[:2] == (level, kind)


def test_paperwork_is_left_out_and_amounts_are_read():
    assert news.classify("Trading Window closure. Intimation under SEBI (Prohibition of Insider Trading) Regulations, 2015") is None
    assert news.amount("order of ₹1,250.5 crore and Rs. 30 lakhs") == 1250.5 and news.amount("INR 5,00,00,000") == 5 and news.amount("15 days") is None
    assert "20% of last year's sales" in news.classify("Received order of Rs 120 crore", 600)[2]
    assert news.classify("Received order of Rs 120 crore", None)[0] == "good"  # size unknown: said rather than missed


RSS = """<rss><channel>{}</channel></rss>"""
ITEM = "<item><title>{}</title><link>{}</link><description>{}</description><pubDate>24-Dec-2026 11:05:00</pubDate></item>"


def feeds(**kw):
    def get(name):
        if kw.get(name) == "down":
            raise nse_eod.NseError("403")
        return news.parse(RSS.format("".join(ITEM.format(*i) for i in kw.get(name, []))).encode())
    return get


def test_news_is_stored_once_and_alerts_by_level():
    store = MemoryStore()
    link = "https://nsearchives.nseindia.com/corporate/x1.pdf"
    get = feeds(announcements=[("Bharat Seats Limited", link, "Resignation of Statutory Auditor|SUBJECT: Change in Auditors"),
                               ("Tinna Rubber And Infrastructure Limited", link + "2", "Received an order of Rs 90 crore|SUBJECT: Bagging of orders"),
                               ("Some Other Limited", link + "3", "Resignation of Statutory Auditor|SUBJECT: Change in Auditors"),
                               ("Reliance Industries Limited", "https://nsearchives.nseindia.com/corporate/RELIANCE_24122026.pdf", "SEBI penalty|SUBJECT: Orders passed")],
                results=[("The Sandur Manganese &amp; Iron Ores Limited", link + "4", "Integrated Filing- Financials|Original|")],
                pledges=[("The Sandur Manganese &amp; Iron Ores Limited", link + "5", "NAME OF PROMOTER(S) : A")])
    table = lambda: {"BHARATSE": {"name": "Bharat Seats Limited", "isin": "INE415D01024", "series": "EQ"}}
    out = news.read(store, ["RELIANCE"], NOW, get, table)
    assert out["new"] == 5 and store.isin_for("BHARATSE") == "INE415D01024"
    got = {a["symbol"]: a for a in store.alerts()}
    assert set(got) == {"BHARATSE", "TINNARUBR", "RELIANCE", "SANDUMA"}
    assert got["BHARATSE"]["kind"] == "growth_review" and got["BHARATSE"]["link"] == link and "before you buy" in got["BHARATSE"]["body"]
    assert "You hold it" in got["RELIANCE"]["body"] and got["TINNARUBR"]["kind"] == "growth_news"
    assert book.state(store, "DUE#SANDUMA")["since"] == "2026-12-24"
    assert news.read(store, ["RELIANCE"], NOW, get, table)["new"] == 0 and len(store.alerts()) == 4


def test_a_day_without_news_is_said():
    store, now = MemoryStore(), datetime.now(timezone.utc)
    down = feeds(announcements="down")
    news.read(store, [], now, down, dict)
    assert not store.alerts()
    news.read(store, [], now + timedelta(hours=25), down, dict)
    assert [a["title"] for a in store.alerts()] == ["Company news is not being read"]


def test_an_empty_file_on_a_trading_day_is_a_problem():
    store = MemoryStore()
    out = news.read(store, [], NOW, feeds(), dict)
    assert out["feeds"]["announcements"] != "ok" and out["items"]["announcements"] == 0 and not book.state(store, "NEWS").get("checked")
    assert news.read(store, [], datetime(2026, 12, 27, 12, tzinfo=IST), feeds(), dict)["feeds"]["announcements"] == "ok"  # a Sunday
    quiet = feeds(announcements=[("Bharat Seats Limited", "https://x/1.pdf", "Trading window closed|SUBJECT: Trading Window")])
    out = news.read(store, [], NOW, quiet, dict)
    assert (out["matched"], out["new"]) == (1, 0) and out["feeds"]["announcements"] == "ok"


# ---------- evening price check ----------

def candles(closes, end=date(2026, 12, 24), volume=1000, last_volume=None):
    days, d = [], end
    while len(days) < len(closes):
        if is_trading_day(d):
            days.append(d)
        d -= timedelta(days=1)
    out = [Candle(ts=nse_eod.day_start(x), open=c, high=c * 1.002, low=c * 0.99, close=c, volume=volume) for x, c in zip(reversed(days), closes)]
    if last_volume:
        out[-1] = out[-1].model_copy(update={"volume": last_volume})
    return out


EVERY = [k for k, _, _ in book.HAND_CHECKS]


def prepared(stage="watching", hand=None):
    store = MemoryStore()
    book.listed(store)
    book.change(store, "TINNARUBR", stage=stage, hand=hand if hand is not None else EVERY)
    store.save_scan("2026-12-24", [], {"market": {"rising": True}})
    return store


def only(symbol, bars):
    def history(s):
        if s != symbol:
            raise ValueError("no candles")
        return bars
    return history


UP = [100 + i * 0.1 for i in range(80)] + [112]


def test_buy_alert_only_for_an_approved_stock_that_breaks_out():
    store = prepared()
    out = daily.run(store, only("TINNARUBR", candles(UP, last_volume=2000)), [])
    a = store.alerts()[0]
    assert out["ready"] == ["TINNARUBR"] and a["kind"] == "growth_buy" and "₹84.00" in a["body"] and "2.5% of your account" in a["body"]
    daily.run(store, only("TINNARUBR", candles(UP, last_volume=2000)), [])
    assert len(store.alerts()) == 1
    for store, held, bars in ((prepared("found"), [], candles(UP, last_volume=2000)), (prepared(hand=EVERY[:4]), [], candles(UP, last_volume=2000)), (prepared(), ["TINNARUBR"], candles(UP, last_volume=2000)), (prepared(), [], candles(UP))):
        assert daily.run(store, only("TINNARUBR", bars), held)["ready"] == [] and not store.alerts()


def test_serious_news_holds_the_buy_until_he_has_read_it():
    store = prepared()
    book.add_news(store, {"symbol": "TINNARUBR", "at": "2026-12-23T10:00:00+05:30", "level": "serious", "kind": "auditor", "title": "x", "text": ""}, "k")
    bars = only("TINNARUBR", candles(UP, last_volume=2000))
    assert daily.run(store, bars, [])["ready"] == []
    app.dependency_overrides[get_store] = lambda: store
    try:
        r = TestClient(app).post("/api/multibagger/TINNARUBR/reviewed").json()
    finally:
        app.dependency_overrides.clear()
    assert next(x for x in r["rows"] if x["symbol"] == "TINNARUBR")["review"] == 0
    assert daily.run(store, bars, [])["ready"] == ["TINNARUBR"]


def test_a_hard_fall_asks_for_a_look_once():
    store = prepared()
    bars = only("TINNARUBR", candles([100] * 80 + [85], last_volume=5000))
    daily.run(store, bars, ["TINNARUBR"])
    daily.run(store, bars, ["TINNARUBR"])
    assert [a["kind"] for a in store.alerts()] == ["growth_review"] and "Fell 15%" in store.alerts()[0]["title"]


# ---------- the slower sell rule ----------

def managed(closes, bought=60, price=None):
    bars = candles(closes)
    opened = bars[-bought].ts.astimezone(IST).date()
    entry = price or bars[-bought].close
    plan = hold.plan_for("X", entry).model_copy(update={"id": "p"})
    return hold.manage(plan, bars, opened, 10, 10, entry, bars[-1].close)


def test_noise_does_not_end_the_trade():
    rise = [100 + i * 0.5 for i in range(260)]
    c = managed(rise[:-6] + [x * 0.9 for x in rise[-6:]])  # a 10% drop, still above the 40-week average
    assert c.action == "hold" and c.rule == "multibagger" and c.average and c.target is None


def test_two_weeks_under_the_average_sell_and_one_does_not():
    flat = [100.0] * 260
    one = managed(flat[:-3] + [97] * 3)  # 24 Dec 2026 is a Thursday with 25 Dec closed: that week is over
    two = managed(flat[:-9] + [97] * 9)
    assert one.action == "hold" and "One more weekly close" in one.detail
    assert two.action == "exit" and two.exit_reason == "average"


def test_the_far_stop_ends_it():
    c = managed([100.0] * 250 + [74.0] * 2)
    assert c.action == "exit" and c.exit_reason == "stop" and c.stop == 75


def test_a_new_listing_has_only_the_stop():
    c = managed([100.0] * 80)
    assert c.action == "hold" and c.average is None and "only the stop-loss" in c.detail


# ---------- the trade desk ----------

def holding(sym="X"):
    return Holding(symbol=sym, quantity=10, average_price=95, last_price=100, pnl=50)


def desk(stage, store=None):
    kite, gate = _Kite(), RiskGate(_Feed())
    kite.holdings = lambda: [holding()]
    return kite, TradeDesk(kite, gate, lambda s: _swing_chart(), store or MemoryStore(), growth=lambda: {"X": stage} if stage else {},
                           history=lambda s: candles([100.0] * 250))


def test_a_holding_on_the_list_gets_the_slow_plan():
    for stage, model in (("watching", "multibagger"), ("found", "multibagger"), (None, None)):
        kite, d = desk(stage)
        d.sync()
        plan = d.gate.open_plan_for("X")
        assert plan is not None and plan.entry_model == model
    kite, d = desk("watching")
    d.sync()
    c = d.breakout_calls()[0]
    assert c.rule == "multibagger" and c.adopted and c.kite_avg_price == 95


def test_an_older_trade_turns_slow_only_when_he_watches_the_stock():
    kite, d = desk(None)
    d.sync()
    assert d.calls()[0].rule == "old"
    d.growth = lambda: {"X": "found"}
    assert d.calls()[0].rule == "old"
    d.growth = lambda: {"X": "watching"}
    c = d.calls()[0]
    assert c.rule == "multibagger" and c.stop == hold.stop_for(d.gate.open_plan_for("X").entry)


def test_a_new_buy_follows_the_live_call_unless_he_watches_the_stock():
    """The live rules are unchanged for every stock he has not put on the list himself."""
    at = datetime(2026, 12, 24, 9, 20, tzinfo=IST)
    for stage, model in (("watching", "multibagger"), ("found", "breakout"), (None, "breakout")):
        store = MemoryStore()
        store.add_call({"symbol": "X", "model": breakout.MODEL, "as_of": "2026-12-23", "rule": "r", "exit_rule": "weak50",
                        "buy": {"price": 100, "stop": 92, "final": 200, "highest": 110}})
        kite, d = desk(stage, store)
        kite.holdings = lambda: []
        kite.fills = [Fill(trade_id="t", order_id="o", symbol="X", side=Side.BUY, quantity=1000, price=100, filled_at=at)]
        d.sync()
        plan = d.gate.open_plan_for("X")
        assert (plan.entry_model, plan.stop) == ((model, 75) if stage == "watching" else (model, 92))
        if stage == "watching":  # 10% of the account with a far stop is what the list asks for, not a broken rule
            assert "against the gate" not in d.pending[next(iter(d.pending))].message


# ---------- the app ----------

@pytest.fixture
def client():
    store = MemoryStore()
    app.dependency_overrides[get_store] = lambda: store
    yield TestClient(app), store
    app.dependency_overrides.clear()


def test_the_review_runs_once_and_respects_his_choices(client):
    c, store = client
    for s, stage in (("EMMVEE", "found"), ("HBLENGINE", "found"), ("LATER", "found"), ("TINNARUBR", "dropped")):
        book.add(store, s, by="screen", stage=stage)
    got = {r["symbol"]: r["stage"] for r in book.listed(store)}
    assert got == {"EMMVEE": "watching", "HBLENGINE": "dropped", "LATER": "found", "TINNARUBR": "dropped"} and "EMMVEE" in store.extras()
    book.change(store, "HBLENGINE", stage="found")
    assert book.get(store, "HBLENGINE")["stage"] == "found" and {r["symbol"]: r["stage"] for r in book.listed(store)}["HBLENGINE"] == "found"


def test_the_list_starts_with_the_ones_worth_following(client, monkeypatch):
    c, store = client
    out = c.get("/api/multibagger").json()
    assert len(out["rows"]) == 10 and {r["symbol"] for r in out["rows"] if r["stage"] == "watching"} == {"SANDUMA", "BHARATSE", "TINNARUBR"}
    assert "DANISH" not in store.extras() and "SANDUMA" in store.extras() and not any(r["checked"] for r in out["rows"])
    every = [h["key"] for h in out["hand_checks"]]
    row = next(r for r in c.put("/api/multibagger/SANDUMA", json={"hand": every}).json()["rows"] if r["symbol"] == "SANDUMA")
    assert row["checked"] and row["stage"] == "watching"
    c.put("/api/multibagger/SANDUMA", json={"stage": "dropped"})
    assert c.post("/api/multibagger", json={"symbol": "SANDUMA"}).status_code == 200 and book.get(store, "SANDUMA")["stage"] == "watching"
    monkeypatch.setattr(news, "companies", lambda: {"NEWCO": {"name": "New Co", "isin": "INE9", "series": "EQ"}, "TTCO": {"name": "T", "isin": "INE8", "series": "BE"}})
    assert c.post("/api/multibagger", json={"symbol": " newco "}).status_code == 200 and store.isin_for("NEWCO") == "INE9"
    assert [c.post("/api/multibagger", json={"symbol": s}).status_code for s in ("NEWCO", "TTCO", "DANISH1")] == [409, 422, 404]
