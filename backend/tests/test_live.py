"""Today's candle for the open chart, live prices of the whole Universe, and which stocks the Universe holds."""
from datetime import date, datetime, timedelta, timezone

import pytest

from app.api import cloud_routes
from app.cloud.candles import MemoryCandleStore
from app.cloud.store import MemoryStore
from app.core.models import Candle
from app.data import live, nse_eod, upstox
from app.data.nse_eod import day_start
from app.data.stored import StoredDataProvider
from app.growth import book
from app.jobs.evening import EveningJob
from tests.test_cloud import SYMS, FakeFeeds

IST = timezone(timedelta(hours=5, minutes=30))
ISIN, TODAY = "INE002A01018", date(2026, 12, 24)  # a Thursday


def at(h: int, m: int, day: date = TODAY) -> datetime:
    return datetime(day.year, day.month, day.day, h, m, tzinfo=IST)


def quarter(h: int, m: int, o: float, hi: float, lo: float, c: float) -> Candle:
    return Candle(ts=at(h, m), open=o, high=hi, low=lo, close=c, volume=10)


@pytest.fixture
def desk(monkeypatch):
    live._bars.clear()
    store, candles = MemoryStore(), MemoryCandleStore()
    store.save_instrument(ISIN, symbol="RELIANCE")
    week = [Candle(ts=day_start(TODAY - timedelta(days=n)), open=100, high=100 + n, low=90, close=95, volume=5) for n in (3, 2, 1)]
    candles.save(ISIN, "1d", week)
    bars = [quarter(9, 15, 96, 99, 95, 98), quarter(13, 0, 98, 120, 97, 110), quarter(13, 15, 110, 111, 80, 105)]
    asked = []
    monkeypatch.setattr(upstox, "fetch_today", lambda key, tf, timeout=0: asked.append((key, tf)) or bars)
    read = lambda tf, now: live.live_candles(StoredDataProvider(store, candles), "RELIANCE", ISIN, tf, now)
    return read, candles, asked


def test_todays_candle_on_each_timeframe(desk):
    read, _, asked = desk
    [d] = read("1d", at(13, 20))
    assert (d.ts, d.open, d.high, d.low, d.close, d.volume) == (day_start(TODAY), 96, 120, 80, 105, 30)  # same stamp as NSE's own bar
    [w] = read("1w", at(13, 20))
    assert w.ts == at(0, 0, TODAY - timedelta(days=3)) and (w.open, w.high, w.low, w.close, w.volume) == (100, 120, 80, 105, 45)
    a, b = read("4h", at(13, 20))
    assert (a.high, a.close, b.open, b.close) == (120, 110, 110, 105)
    assert asked == [(f"NSE_EQ|{ISIN}", "15m")]  # one Upstox call for all three


def test_no_candle_without_trading(desk):
    read, _, asked = desk
    assert read("1d", at(9, 5)) == [] and read("1d", at(11, 0, date(2026, 12, 25))) == [] and read("1d", at(11, 0, date(2026, 12, 26))) == []
    assert not asked


def test_the_official_bar_wins_once_the_market_has_closed(desk):
    read, candles, _ = desk
    candles.save(ISIN, "1d", [Candle(ts=day_start(TODAY), open=96, high=120, low=80, close=104, volume=99)])
    assert read("1d", at(13, 20))[0].close == 105  # still trading: a stored bar of today is unfinished
    assert read("1d", at(18, 30))[0].close == 104
    assert read("1w", at(18, 30))[0].volume == 15 + 99


def test_index_stocks_are_looked_up_in_one_read(monkeypatch):
    store = MemoryStore()
    store.save_universe({"candidates": [{"symbol": f"S{i}", "isin": f"I{i}"} for i in range(500)]})
    store.save_instrument("IX", symbol="EXTRA")
    looked = []
    monkeypatch.setattr(store, "isin_for", lambda s: looked.append(s) or MemoryStore.isin_for(store, s))
    monkeypatch.setattr(upstox, "ltp", lambda keys: {k: {"ltp": 10.0, "prev_close": 8.0} for k in keys})
    cloud_routes._quotes.clear()
    got = cloud_routes.quotes(",".join([f"S{i}" for i in range(500)] + ["EXTRA"]), store)["quotes"]
    cloud_routes._quotes.clear()
    assert len(got) == 501 and looked == ["EXTRA"] and got[0]["change_pct"] == 25


def test_long_lists_are_asked_in_parts(monkeypatch):
    urls = []
    monkeypatch.setattr(upstox, "_get", lambda url, timeout: urls.append(url) or {"status": "success", "data": {}})
    upstox.ltp([f"NSE_EQ|INE{i:09d}" for i in range(600)])
    assert len(urls) == 3 and max(map(len, urls)) < 8000


HEAD = ("ScripCode,Symbol,Nse Exclusive,Status,Series,GSM,Long_Term_Additional_Surveillance_Measure (Long Term ASM),Unsolicited_SMS,"
        "Short_Term_Additional_Surveillance_Measure (Short Term ASM)")


def test_surveillance_file():
    rows = [f"NA,OK{i},N,A,EQ,100,100,100,100" for i in range(1200)] + ["NA,GSMZERO,N,A,BE,0,100,100,100", "NA,LONG,N,A,EQ,100,1,100,100",
                                                                       "NA,SHORT,N,A,EQ,100,100,100,2", "NA,SMS,N,A,EQ,100,100,1,100"]
    assert nse_eod.parse_surveillance("\n".join([HEAD, *rows])) == {"GSMZERO", "LONG", "SHORT"}
    for bad in ("\n".join([HEAD.replace("GSM", "Other"), *rows]), HEAD, ""):  # never read as "nobody is under surveillance"
        with pytest.raises(nse_eod.NseError):
            nse_eod.parse_surveillance(bad)


def test_very_high_pledges():
    head = HEAD + ",Pledge,Add-on_PB,Total Pledge,The Overall encumbered share in the scrip is more than 50 Percent."
    rows = [f"NA,OK{i},N,A,EQ,100,100,100,100,100,1,100,100" for i in range(1200)] + [
        "NA,MEASURE,N,A,EQ,100,100,100,100,1,100,100,100", "NA,ALL,N,A,EQ,100,100,100,100,100,100,1,100", "NA,LOCKED,N,A,EQ,100,100,100,100,100,100,100,0"]
    assert nse_eod.parse_pledged("\n".join([head, *rows])) == {"MEASURE", "ALL", "LOCKED"}
    with pytest.raises(nse_eod.NseError):
        nse_eod.parse_pledged("\n".join([HEAD, *rows]))


def test_universe_adds_held_and_multibagger_stocks_and_drops_surveilled_ones(monkeypatch):
    more = {"GROW": "INE000GROW01", "WATCHED": "INE00WATCH01", "BOUGHT": "INE0BOUGHT01"}
    feeds = FakeFeeds()
    monkeypatch.setitem(SYMS, "GROW", more["GROW"])
    for s, i in more.items():
        monkeypatch.setitem(SYMS, s, i)
    src = feeds.sources()
    src.index_list = lambda: [{"symbol": s, "isin": i, "name": s, "sector": "IT"} for s, i in SYMS.items() if s not in more]
    src.surveillance = lambda: {"TCS", "WATCHED", "BOUGHT"}
    src.day_report = lambda d: nse_eod.DayReport({s: 20_000.0 for s in SYMS if s not in more}, [])  # the three don't pass the numbers
    store, candles = MemoryStore(), MemoryCandleStore()
    for s in ("GROW", "WATCHED"):
        book.add(store, s, by="you", stage="watching")
    book.add(store, "FOUND", by="screen")
    job = lambda: EveningJob(store, candles, today=feeds.today(), sources=src, held=lambda: ["BOUGHT"])
    out = job().run()
    _, rows = store.latest_scan()
    got = {r["symbol"]: r for r in rows}
    assert set(got) == set(SYMS) - {"TCS", "WATCHED"}  # what he holds stays, whatever its state
    assert got["GROW"]["list"] == got["BOUGHT"]["list"] == "own" and "Multibagger" in got["GROW"]["reason"] and "hold" in got["BOUGHT"]["reason"]
    assert got["GROW"]["close"] and got["GROW"]["data"]["4h"]["status"] == "ok"
    assert out["left_out"] == {"WATCHED": "under ASM/GSM surveillance"}
    src.surveillance = lambda: set()  # it comes back the evening it is off the list, not a week later
    job().run()
    assert {"TCS", "WATCHED"} <= {r["symbol"] for r in store.latest_scan()[1]}
