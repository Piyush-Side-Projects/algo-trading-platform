"""Cloud backend: store (memory + DynamoDB via moto), data parsers, evening job, Access login check, API."""
import io
import time
import zipfile
from datetime import date, datetime, timedelta, timezone

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.cloud_routes import router as cloud_router
from app.backtest.store import BundleStore
from app.cloud.auth import AccessAuthMiddleware
from app.cloud.candles import MemoryCandleStore, S3CandleStore
from app.cloud.store import DynamoStore, MemoryStore, get_store
from app.config import Settings
from app.core.models import Candle
from app.data import nse_eod, upstox
from app.data.simulated import SimulatedDataProvider
from app.jobs.evening import EveningJob, Sources
from app.picks import profits
from app.scan import universe as uni

IST = timezone(timedelta(hours=5, minutes=30))


def bar(day: date, close: float, hour: int = 9, minute: int = 15) -> Candle:
    ts = datetime(day.year, day.month, day.day, hour, minute, tzinfo=IST).astimezone(timezone.utc)
    return Candle(ts=ts, open=close, high=close + 1, low=close - 1, close=close, volume=100)


# ---------- state store ----------

@pytest.fixture(params=["memory", "dynamo"])
def store(request):
    if request.param == "memory":
        yield MemoryStore()
        return
    moto = pytest.importorskip("moto")
    import boto3
    with moto.mock_aws():
        boto3.client("dynamodb", region_name="ap-south-1").create_table(
            TableName="state", BillingMode="PAY_PER_REQUEST",
            KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}, {"AttributeName": "sk", "KeyType": "RANGE"}],
            AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"}, {"AttributeName": "sk", "AttributeType": "S"}])
        yield DynamoStore("state", region="ap-south-1")


def test_alerts_unread_dedupe_and_mark_read(store):
    a = store.add_alert("digest", "Scan", "body")
    assert store.add_alert("opportunity", "TCS in zone", "x", symbol="TCS", price=1.5, dedupe="tcs#1") is not None
    assert store.add_alert("opportunity", "TCS in zone", "x", symbol="TCS", dedupe="tcs#1") is None  # retry: no repeat
    assert sum(1 for x in store.alerts() if not x["read"]) == 2
    assert store.mark_alerts_read({a["id"]}) == 1
    assert store.mark_alerts_read() == 1
    assert store.mark_alerts_read() == 0
    assert all(x["read"] for x in store.alerts())
    assert store.alerts()[0]["title"] == "TCS in zone"  # newest first


def test_atomic_counters_and_transitions(store):
    d = date(2026, 12, 18)
    store.add_day(d, r_lost=1.0, trades=1)
    assert store.add_day(d, r_lost=0.5, trades=1) == {"r_lost": 1.5, "trades": 2}
    store.put({"pk": "PLAN#INE1", "sk": "ACTIVE", "status": "LOCKED"})
    assert store.update_if("PLAN#INE1", "ACTIVE", "status", "LOCKED", "TAKEN")
    assert not store.update_if("PLAN#INE1", "ACTIVE", "status", "LOCKED", "TAKEN")  # a double tap loses
    assert store.update_if("PLAN#INE1", "ACTIVE", "used", None, True)  # "not set yet" -> set, once
    assert not store.update_if("PLAN#INE1", "ACTIVE", "used", None, True)
    assert not store.update_if("PLAN#NONE", "ACTIVE", "used", None, True)  # missing item


def test_scan_calls_instruments_roundtrip(store):
    store.save_scan("2026-12-18", [{"symbol": "TCS", "list": "radar", "close": 4100.5}], {"counts": {"radar": 1}})
    head, rows = store.latest_scan()
    assert head["as_of"] == "2026-12-18" and rows[0]["close"] == 4100.5 and "pk" not in rows[0]
    store.add_call({"symbol": "TCS", "entry": 4000.0})
    assert store.calls()[0]["entry"] == 4000.0
    store.save_instrument("INE467B01029", symbol="TCS", sector="IT")
    store.save_instrument("INE467B01029", kite_token=2953217)
    assert store.isin_for("tcs") == "INE467B01029"
    assert store.instrument("INE467B01029") | {} == {"isin": "INE467B01029", "symbol": "TCS", "sector": "IT", "kite_token": 2953217}


# ---------- candle store (Parquet) ----------

@pytest.fixture(params=["memory", "s3"])
def candles(request):
    if request.param == "memory":
        yield MemoryCandleStore()
        return
    moto = pytest.importorskip("moto")
    import boto3
    with moto.mock_aws():
        boto3.client("s3", region_name="ap-south-1").create_bucket(
            Bucket="candles", CreateBucketConfiguration={"LocationConstraint": "ap-south-1"})
        yield S3CandleStore("candles", client=boto3.client("s3", region_name="ap-south-1"))


def test_candles_merge_and_replace(candles):
    d0 = date(2025, 12, 30)
    assert candles.load("INE002A01018", "1d") == []
    candles.save("INE002A01018", "1d", [bar(d0, 100), bar(d0 + timedelta(days=1), 101)])
    candles.save("INE002A01018", "1d", [bar(d0 + timedelta(days=1), 102), bar(date(2026, 1, 2), 103)])
    got = candles.load("INE002A01018", "1d")
    assert [c.close for c in got] == [100, 102, 103] and got[0].volume == 100  # same-day bar replaced
    candles.save("INE002A01018", "1d", [bar(d0, 50)], replace=True)
    assert [c.close for c in candles.load("INE002A01018", "1d")] == [50]
    if isinstance(candles, S3CandleStore):
        candles._cache.clear()  # read back from the Parquet file itself
        assert [c.close for c in candles.load("INE002A01018", "1d")] == [50]


def test_s3_cache_keeps_only_recent_series(monkeypatch):
    pytest.importorskip("moto")
    import boto3
    import moto

    from app.cloud import candles as mod
    monkeypatch.setattr(mod, "CACHE_MAX_SERIES", 3)
    with moto.mock_aws():
        boto3.client("s3", region_name="ap-south-1").create_bucket(
            Bucket="candles", CreateBucketConfiguration={"LocationConstraint": "ap-south-1"})
        store = S3CandleStore("candles", client=boto3.client("s3", region_name="ap-south-1"))
        for i in range(5):
            store.save(f"ISIN{i}", "1h", [bar(date(2026, 1, 2), 100 + i)])
        assert list(store._cache) == [("ISIN2", "1h"), ("ISIN3", "1h"), ("ISIN4", "1h")]
        assert [c.close for c in store.load("ISIN0", "1h")] == [100]  # evicted series is read back from S3


# ---------- parsers ----------

def test_parse_upstox_candles_oldest_first():
    payload = {"status": "success", "data": {"candles": [
        ["2026-12-18T10:15:00+05:30", 11.0, 11.5, 10.5, 11.2, 200, 0],
        ["2026-12-18T09:15:00+05:30", 10.0, 10.5, 9.5, 10.2, 100, 0],
        ["bad row"]]}}
    got = upstox.parse_candles(payload)
    assert [c.close for c in got] == [10.2, 11.2] and got[0].ts.astimezone(IST).hour == 9
    with pytest.raises(upstox.UpstoxError):
        upstox.parse_candles({"status": "error", "errors": [{"message": "Invalid instrument key"}]})
    assert upstox.stock_key("INE002A01018") == "NSE_EQ|INE002A01018"


def test_upstox_hourly_range_is_split_into_quarters(monkeypatch):
    urls = []
    monkeypatch.setattr(upstox, "_get", lambda url, timeout: urls.append(url) or {"status": "success", "data": {"candles": []}})
    monkeypatch.setattr(upstox, "MIN_GAP_S", 0)
    upstox.fetch("NSE_EQ|INE002A01018", "1h", None, today=date(2026, 12, 18))
    assert len(urls) == 3 and all("/hours/1/" in u and "NSE_EQ%7CINE002A01018" in u for u in urls)
    urls.clear()
    upstox.fetch("NSE_EQ|INE002A01018", "1d", "5d", today=date(2026, 12, 18))
    assert len(urls) == 1 and urls[0].endswith("/days/1/2026-12-18/2026-12-11")


def test_results_dates_from_board_meetings_rss():
    rss = b"""<rss><channel><item><title>Tata Consultancy Services Limited</title>
      <description>Board Meeting on 22-Dec-2026 to consider Financial Results</description></item>
      <item><title>Infosys Limited</title><description>Board Meeting on 15-Dec-2026 to consider Financial Results</description></item>
      <item><title>Reliance Industries Ltd</title><description>Board Meeting on 23-Dec-2026 for Fund Raising</description></item>
      </channel></rss>"""
    names = {"TCS": "Tata Consultancy Services Ltd.", "INFY": "Infosys Limited", "RELIANCE": "Reliance Industries Limited"}
    got = nse_eod.parse_board_meetings_rss(rss, names, date(2026, 12, 20))
    assert got == {"TCS": "2026-12-22"}  # past meeting and non-results meeting left out


BHAV = """TradDt,BizDt,Sgmt,Src,FinInstrmTp,FinInstrmId,ISIN,TckrSymb,SctySrs,XpryDt,FininstrmActlXpryDt,StrkPric,OptnTp,FinInstrmNm,OpnPric,HghPric,LwPric,ClsPric,LastPric,PrvsClsgPric,UndrlygPric,SttlmPric,OpnIntrst,ChngInOpnIntrst,TtlTradgVol,TtlTrfVal,TtlNbOfTxsExctd,SsnId,NewBrdLotQty,Rmks,Rsvd1,Rsvd2,Rsvd3,Rsvd4
2026-12-18,2026-12-18,CM,NSE,STK,2885,INE002A01018,RELIANCE,EQ,,,,,RELIANCE INDUSTRIES LTD,1500.00,1520.50,1495.10,1510.25,1511.00,1498.00,,1510.25,,,1234567,1.8E9,50000,F1,1,,,,,
2026-12-18,2026-12-18,CM,NSE,STK,999,INE000000000,SOMEBOND,GS,,,,,BOND,100,100,100,100,100,100,,100,,,10,1000,1,F1,1,,,,,
"""


def test_parse_bhavcopy_keeps_equity_rows():
    got = nse_eod.parse_bhavcopy(BHAV)
    assert list(got) == ["RELIANCE"]
    r = got["RELIANCE"]
    c = r.candle
    assert (c.open, c.high, c.low, c.close, c.volume) == (1500.0, 1520.5, 1495.1, 1510.25, 1234567)
    assert c.ts.astimezone(IST).date() == date(2026, 12, 18)
    assert (r.isin, r.series, r.turnover) == ("INE002A01018", "EQ", 1.8e9)


def test_bhavcopy_zip_shape():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("BhavCopy_NSE_CM_0_0_0_20261218_F_0000.csv", BHAV)
    with zipfile.ZipFile(io.BytesIO(buf.getvalue())) as z:
        assert nse_eod.parse_bhavcopy(z.read(z.namelist()[0]).decode()).keys() == {"RELIANCE"}


def test_parse_index_list_and_instrument_join():
    from app.data import instruments
    raw = "Company Name,Industry,Symbol,Series,ISIN Code\nReliance Industries Ltd.,Oil Gas & Consumable Fuels,RELIANCE,EQ,INE002A01018\n"
    assert nse_eod.parse_index_list(raw) == [{"symbol": "RELIANCE", "isin": "INE002A01018", "name": "Reliance Industries Ltd.",
                                             "sector": "Oil Gas & Consumable Fuels", "series": "EQ"}]
    kite = instruments.parse_kite(b"instrument_token,exchange_token,tradingsymbol,name,last_price,expiry,strike,tick_size,lot_size,instrument_type,segment,exchange\n"
                                  b"738561,2885,RELIANCE,RELIANCE INDUSTRIES,0,,0,0.1,1,EQ,NSE,NSE\n")
    upstox = instruments.parse_upstox(b'[{"segment":"NSE_EQ","instrument_key":"NSE_EQ|INE002A01018","trading_symbol":"RELIANCE",'
                                      b'"isin":"INE002A01018","instrument_type":"EQ"}]')
    joined = instruments.join_on_isin({"RELIANCE": "INE002A01018"}, kite, upstox)
    assert joined["INE002A01018"] == {"upstox_key": "NSE_EQ|INE002A01018", "upstox_symbol": "RELIANCE",
                                      "kite_token": 738561, "kite_symbol": "RELIANCE"}


# ---------- universe filters and badges ----------

def _daily(n: int, close: float, vol: int) -> list[Candle]:
    return [bar(date(2026, 1, 1) + timedelta(days=i), close) .model_copy(update={"volume": vol}) for i in range(n)]


def test_universe_hard_filters():
    cands = [{"symbol": s, "isin": f"IN{s}"} for s in ("GOOD", "THIN", "CHEAP", "IPO", "NEW", "TTOT", "ASM")]
    big = 300_000  # x ₹1,000 = ₹30 crore a day
    daily = {"INGOOD": _daily(250, 1000, big), "INTHIN": _daily(250, 1000, 100_000), "INCHEAP": _daily(250, 80, 10_000_000),
             "INIPO": _daily(40, 1000, big), "INNEW": _daily(70, 1000, big), "INTTOT": _daily(250, 1000, big), "INASM": _daily(250, 1000, big)}
    inp = uni.FilterInputs(series={"TTOT": "BE"}, surveillance={"ASM"})
    members, excluded = uni.apply_filters(cands, daily, inp, uni.FilterRules())
    assert [m["symbol"] for m in members] == ["GOOD", "NEW"] and members[0]["turnover_cr"] == 30.0  # 70 bars is enough
    why = {e["symbol"]: " ".join(e["reasons"]) for e in excluded}
    assert "turnover" in why["THIN"] and "price" in why["CHEAP"] and "daily bars" in why["IPO"]
    assert "trade-to-trade" in why["TTOT"] and "ASM" in why["ASM"]
    # sources down: those two filters are skipped, not applied to everyone
    members, _ = uni.apply_filters(cands, daily, uni.FilterInputs(series=None, surveillance=None), uni.FilterRules())
    assert {m["symbol"] for m in members} == {"GOOD", "NEW", "TTOT", "ASM"}


def test_badges():
    today = date(2026, 12, 18)  # a Friday
    b = uni.badges("TCS", "IT", today, {"TCS": "2026-12-22"}, {"TCS"})
    assert {"kind": "sector", "label": "IT"} in b
    assert any(x["kind"] == "results" and "2 sessions" in x["label"] for x in b)
    assert any(x["kind"] == "fo_ban" and x["level"] == "warn" for x in b)
    assert any("not checked" in x["label"] for x in uni.badges("TCS", None, today, None, None))
    assert uni.badges("TCS", None, today, {"TCS": "2027-02-01"}, set()) == []


# ---------- evening job ----------

SYMS = {"RELIANCE": "INE002A01018", "TCS": "INE467B01029", "INFY": "INE009A01021"}


class FakeFeeds:
    """Simulated history as 'Upstox', a bar after it as today's NSE bhavcopy, and stub NSE lists."""

    def __init__(self, hourly_ok: bool = True, nse_ok: bool = True, lists_ok: bool = True, nse_history: bool = False):
        self.sim = SimulatedDataProvider()
        self.nse_history = nse_history
        self.hourly_ok, self.nse_ok, self.lists_ok = hourly_ok, nse_ok, lists_ok
        self.calls: list[tuple] = []

    def today(self, sym="RELIANCE") -> date:
        """The last simulated 1h session, so daily and 1h data end on the same day like real feeds."""
        return self.sim.history(sym, "1h", 1)[-1].ts.astimezone(IST).date()

    def daily(self, sym):
        # volume x1000 so the simulated stocks clear the ₹25 crore turnover filter
        return [c.model_copy(update={"volume": c.volume * 1000}) for c in self.sim.history(sym, "1d", 1200)
                if c.ts.astimezone(IST).date() < self.today(sym)]

    def history(self, key, interval, rng=None):
        isin = key.split("|", 1)[1]
        sym = next((s for s, i in SYMS.items() if i == isin), isin)
        self.calls.append((sym, interval, rng))
        if interval == "1h" and not self.hourly_ok:
            raise upstox.UpstoxError("HTTP Error 429: Too Many Requests")
        return self.daily(sym) if interval == "1d" else self.sim.history(sym, "1h", 1200)

    def bhav(self, d):
        if not self.nse_ok:
            raise nse_eod.NseError("403 Forbidden")
        if d != self.today():
            if not self.nse_history:
                raise nse_eod.NotPublished(f"no file for {d}")  # history then comes from Upstox
            hist = {s: next((c for c in self.daily(s) if c.ts.astimezone(IST).date() == d), None) for s in SYMS}
            return {s: nse_eod.BhavRow(s, SYMS[s], "EQ", c, 1e9) for s, c in hist.items() if c}
        return {s: nse_eod.BhavRow(s, isin, "EQ", bar(d, round(self.daily(s)[-1].close * 1.002, 2)), 1e9) for s, isin in SYMS.items()}

    def index_close(self, d):
        if not self.nse_ok:
            raise nse_eod.NseError("403 Forbidden")
        bars = [c for c in self.daily("RELIANCE") if c.ts.astimezone(IST).date() == d]
        if not bars and d != self.today():
            raise nse_eod.NotPublished(f"no index file for {d}")
        return bars[0] if bars else bar(d, 24000.0)

    def _lists(self, out):
        if not self.lists_ok:
            raise nse_eod.NseError("403 Forbidden")
        return out

    def report(self, d):
        """Every stock worth ₹20,000 crore; its P/E below says how the profit grew."""
        if not self.nse_ok:
            raise nse_eod.NseError("403 Forbidden")
        return nse_eod.DayReport({s: 20_000.0 for s in SYMS}, [])

    def pe(self, d):
        ago = (self.today() - d).days
        return {s: 60.0 if ago > 300 else 50.0 if ago > 100 else 40.0 for s in SYMS}

    def sources(self) -> Sources:
        return Sources(day_report=self.report, pe=self.pe, companies=dict, bhavcopy=self.bhav, history=self.history,
                       index_list=lambda: self._lists([{"symbol": s, "isin": i, "name": s, "sector": "IT"} for s, i in SYMS.items()]),
                       surveillance=lambda: self._lists(set()), pledged=lambda: self._lists(set()), results=lambda names=None: self._lists({}),
                       fo_ban=lambda d: self._lists(set()), index_close=self.index_close, kite_master=lambda: {"TCS": {"kite_token": 1, "kite_symbol": "TCS"}},
                       upstox_master=lambda: {})


def run_job(feeds, store=None, candles=None, today=None):
    store, candles = store or MemoryStore(), candles or MemoryCandleStore()
    out = EveningJob(store, candles, today=today or feeds.today(), sources=feeds.sources()).run()
    return out, store, candles


def test_evening_job_scans_and_writes_results():
    feeds = FakeFeeds()
    out, store, candles = run_job(feeds)
    head, rows = store.latest_scan()
    assert head["as_of"] == out["as_of"] and len(rows) == 3 and out["members"] == 3
    assert sum(out["counts"].values()) == 3
    for r in rows:
        assert r["list"] == "universe" and "results are not read yet" in r["reason"] and r["pick"]["year"] == 0.5 and r["theme"]
        assert r["data"]["1d"]["status"] == "ok" and r["data"]["4h"]["status"] == "ok"
        assert r["isin"] == SYMS[r["symbol"]] and {"kind": "sector", "label": "IT"} in r["badges"]
    # candles are stored per ISIN; today's NSE bar was appended to the Upstox backfill
    assert candles.load("INE002A01018", "1d")[-1].ts.astimezone(IST).date() == feeds.today()
    assert store.instrument("INE467B01029")["kite_token"] == 1
    assert store.universe()["checks"]["asm_gsm"] == "ok"
    assert any(a["kind"] == "digest" for a in store.alerts())
    assert store.calls() == []  # no buy before the company checks
    # a second run (a retry) adds no duplicate calls or alerts, and fetches only the last few 1h days
    n_alerts = len(store.alerts())
    run_job(feeds, store, candles)
    assert store.calls() == [] and len(store.alerts()) == n_alerts
    assert ("RELIANCE", "1h", "5d") in feeds.calls


def test_rerun_after_midnight_keeps_the_session_date():
    """A rerun at 00:50 IST must not take the next session's date, or that evening's digest would be deduped away."""
    feeds = FakeFeeds()
    session = feeds.today()
    out, store, candles = run_job(feeds)
    assert out["as_of"] == session.isoformat()
    late, _, _ = run_job(feeds, store, candles, today=session + timedelta(days=1))
    assert late["as_of"] == session.isoformat()
    assert sum(1 for a in store.alerts() if a["kind"] == "digest") == 1


def test_evening_job_flags_missing_4h_and_source_outages():
    feeds, store, candles = FakeFeeds(hourly_ok=False, nse_ok=False, lists_ok=False), MemoryStore(), MemoryCandleStore()
    bundles = BundleStore()
    bundles.save("picks", profits.read(feeds.today() - timedelta(days=1), lambda d: nse_eod.DayReport({s: 20_000.0 for s in SYMS}, []), feeds.pe))
    out = EveningJob(store, candles, today=feeds.today(), sources=feeds.sources(), bundles=bundles).run()
    _, rows = store.latest_scan()
    assert rows, "goes on with the company values of the evening before"
    r = next(x for x in rows if x["symbol"] in SYMS)
    assert r["data"]["4h"]["status"] == "missing" and "429" in r["data"]["4h"]["note"]
    assert r["data"]["1d"]["source"] == "upstox"  # NSE was down, Upstox filled in
    assert any(b["label"] == "F&O ban not checked" for b in r["badges"])
    assert store.universe()["checks"]["asm_gsm"].startswith("not checked")
    assert out["sources"]["bhavcopy"].startswith("not checked")
    assert any(a["kind"] == "data" for a in store.alerts())


def test_split_gap_refetches_adjusted_history():
    feeds = FakeFeeds()
    _, store, candles = run_job(feeds)
    today = feeds.today()
    last = candles.load("INE002A01018", "1d")[-1]
    nxt = today + timedelta(days=1)
    job = EveningJob(store, candles, today=nxt, sources=Sources(
        bhavcopy=lambda d: {"RELIANCE": nse_eod.BhavRow("RELIANCE", "INE002A01018", "EQ", bar(nxt, last.close / 2), 1e9)},
        history=feeds.history, day_report=feeds.report, pe=feeds.pe, companies=dict))
    job.bhav, job.notes["bhavcopy"] = job.src.bhavcopy(nxt), "ok"
    q = job.update_daily({"symbol": "RELIANCE", "isin": "INE002A01018"})
    assert "split" in q["note"] and q["source"] == "upstox"


# ---------- Access login check ----------

TEAM = "team.cloudflareaccess.com"
AUD = "aud-tag-123"


def make_app(require=True, **overrides):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    s = Settings(require_auth=require, access_team_domain=overrides.get("team", TEAM), access_aud=overrides.get("aud", AUD),
                 access_emails=overrides.get("emails", "me@example.com"))
    app = FastAPI()
    app.add_middleware(AccessAuthMiddleware, settings=s, key=key.public_key())
    app.dependency_overrides[get_store] = lambda: STORE
    app.include_router(cloud_router)
    return TestClient(app), key


STORE = MemoryStore()


def token(key, email="me@example.com", aud=AUD, iss=f"https://{TEAM}", exp=300):
    now = int(time.time())
    return jwt.encode({"email": email, "aud": [aud], "iss": iss, "iat": now, "exp": now + exp}, key, algorithm="RS256")


def test_access_check_allows_only_valid_logins():
    client, key = make_app()
    assert client.get("/api/alerts").status_code == 401
    ok = client.get("/api/alerts", headers={"Cf-Access-Jwt-Assertion": token(key)})
    assert ok.status_code == 200 and "unread" in ok.json()
    assert client.get("/api/alerts", cookies={"CF_Authorization": token(key)}).status_code == 200
    assert client.get("/api/alerts", headers={"Cf-Access-Jwt-Assertion": token(key, email="x@evil.com")}).status_code == 403
    assert client.get("/api/alerts", headers={"Cf-Access-Jwt-Assertion": token(key, aud="other")}).status_code == 401
    assert client.get("/api/alerts", headers={"Cf-Access-Jwt-Assertion": token(key, iss="https://evil")}).status_code == 401
    assert client.get("/api/alerts", headers={"Cf-Access-Jwt-Assertion": token(key, exp=-10)}).status_code == 401
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    assert client.get("/api/alerts", headers={"Cf-Access-Jwt-Assertion": token(other)}).status_code == 401


def test_access_check_fails_closed_when_unconfigured():
    client, key = make_app(aud="")
    assert client.get("/api/alerts", headers={"Cf-Access-Jwt-Assertion": token(key)}).status_code == 503


def test_access_check_off_locally():
    client, _ = make_app(require=False)
    assert client.get("/api/alerts").status_code == 200


# ---------- API ----------

def test_scan_and_alert_routes():
    client, _ = make_app(require=False)
    STORE.save_scan("2026-12-18", [{"symbol": "TCS", "list": "own", "reason": "x"},
                                   {"symbol": "INFY", "list": "opportunity", "reason": "y", "notice": "bonus shares"}], {"counts": {}})
    STORE.add_alert("digest", "Evening scan", "body")
    s = client.get("/api/scan").json()
    assert s["as_of"] == "2026-12-18" and [r["symbol"] for r in s["rows"]] == ["INFY", "TCS"]
    assert "pk" not in s["rows"][0]
    assert client.get("/api/scan", params={"list_": "nope"}).status_code == 400
    a = client.get("/api/alerts").json()
    assert a["unread"] >= 1
    client.post("/api/alerts/read", json={})
    assert client.get("/api/alerts").json()["unread"] == 0
    assert "TCS" in client.get("/api/data/status").json()["stocks"]


# ---------- scanner lists ----------

def _res(close: float, state="waiting", outcome="open", first_failed="entry", direction="bullish", bias_ok=True):
    from types import SimpleNamespace as NS
    from app.scan.scanner import classify  # noqa: F401
    candles = [bar(date(2026, 12, 1) + timedelta(days=i), 100 + i) for i in range(29)] + [bar(date(2026, 12, 30), close)]
    stages = [NS(stage="bias", status="pass" if bias_ok else "fail")]
    st = NS(sweep_index=25, direction=direction, stages=stages, passed=5 if first_failed == "entry" else 3,
            first_failed=first_failed, blocker="blocked", ote_id=1)
    o = NS(id=1, zone=[110.0, 115.0], limit_entry=112.0, stop=105.0, t1=130.0, final=150.0, r_final=5.4, state=state, outcome=outcome)
    return NS(symbol="TEST", htf_trend="bullish", candles=candles, seven_stage=NS(current=st), ote=NS(setups=[o]))


def test_scanner_lists():
    from app.scan.scanner import classify
    assert classify(_res(112.0))["list"] == "opportunity"  # in the zone after confirmation
    r = classify(_res(125.0))
    assert r["list"] == "radar" and r["zone_low"] == 110.0  # above the zone: waiting for the pullback
    assert classify(_res(125.0, first_failed="trap"))["list"] == "radar"  # bias holds, trap not printed yet
    assert classify(_res(112.0, first_failed="trap"))["list"] == "universe"  # in zone but no confirmation: not a buy
    assert classify(_res(120.0, state="entry"))["list"] == "opportunity"  # filled and still open
    assert classify(_res(104.0))["list"] == "universe"  # below the stop
    assert classify(_res(112.0, direction="bearish"))["reason"].startswith("Bearish")
    assert classify(_res(112.0, bias_ok=False))["list"] == "universe"
    assert classify(_res(112.0, first_failed="risk"))["list"] == "universe"


def test_evening_job_out_of_time_saves_partial_scan_and_next_run_finishes():
    import time as _t

    feeds = FakeFeeds()
    store, candles = MemoryStore(), MemoryCandleStore()
    late = EveningJob(store, candles, today=feeds.today(), sources=feeds.sources(), deadline=_t.monotonic() - 1).run()
    assert late["partial"] is True and "time_budget" in late["sources"]
    assert store.latest_scan()[0] is not None  # a scan is saved even when out of time
    done = EveningJob(store, candles, today=feeds.today(), sources=feeds.sources()).run()
    assert done["partial"] is False and done["members"] == 3


def test_evening_job_stops_calling_upstox_after_repeated_failures(monkeypatch):
    from app.jobs import evening as ev

    monkeypatch.setattr(ev, "HISTORY_TRIP", 2)
    feeds = FakeFeeds()
    calls = []

    def blocked(key, interval, rng=None):
        calls.append(key)
        raise upstox.UpstoxError("HTTP Error 403: Forbidden")
    src = feeds.sources()
    src.history = blocked
    out = EveningJob(MemoryStore(), MemoryCandleStore(), today=feeds.today(), sources=src, workers=1).run()
    assert len(calls) == ev.HISTORY_TRIP
    assert out["sources"]["upstox_history"].startswith("skipped")



def test_evening_job_builds_daily_history_from_nse_files_when_upstox_is_blocked():
    feeds = FakeFeeds(nse_history=True)
    src = feeds.sources()

    def blocked(key, interval, rng=None):
        raise upstox.UpstoxError("HTTP Error 429: Too Many Requests")
    src.history = blocked
    store, candles = MemoryStore(), MemoryCandleStore()
    out = EveningJob(store, candles, today=feeds.today(), sources=src).run()
    assert out["sources"]["nse_history"].startswith("ok")
    assert len(candles.load(SYMS["TCS"], "1d")) >= 200
    assert out["members"] == 3  # history from NSE is enough for the filters
    assert store.get("BHAV#INGESTED", "STATE")["days"]


def test_new_listing_stays_in_universe_with_a_reason_and_rule_change_refilters():
    feeds = FakeFeeds()
    store, candles = MemoryStore(), MemoryCandleStore()
    EveningJob(store, candles, today=feeds.today(), sources=feeds.sources()).run()
    # a recent IPO: too few sessions for the 3 month comparison
    isin = SYMS["TCS"]
    candles.save(isin, "1d", candles.load(isin, "1d")[-80:], replace=True)
    job = EveningJob(store, candles, today=feeds.today(), sources=feeds.sources())
    out = job.run()
    assert out["members"] == 3 and next(r for r in store.latest_scan()[1] if r["symbol"] == "TCS")["list"] != "opportunity"
    candles.save(isin, "1d", candles.load(isin, "1d")[-60:], replace=True)
    row = job.read_breakouts([{"symbol": "TCS", "isin": isin}], [], [], out["as_of"])["rows"]["TCS"]
    assert row["list"] == "universe" and row["reason"].startswith("New listing: 60 sessions")
    # changed filter rules refilter the stored universe at once instead of waiting a week
    u = store.universe()
    store.save_universe({**u, "rules": {**u["rules"], "min_history_days": 200}})
    assert job.refresh_universe(job.candidates())["rules"]["min_history_days"] == 60


def test_universe_not_saved_when_most_stocks_lack_history():
    feeds = FakeFeeds()
    src = feeds.sources()

    def blocked(key, interval, rng=None):
        raise upstox.UpstoxError("HTTP Error 429: Too Many Requests")
    src.history = blocked
    store = MemoryStore()
    out = EveningJob(store, MemoryCandleStore(), today=feeds.today(), sources=src).run()
    assert out["members"] == 0 and out["sources"]["universe"].startswith("not saved")
    assert store.universe() is None



def test_parse_nse_index_close_file():
    raw = ("Index Name,Index Date,Open Index Value,High Index Value,Low Index Value,Closing Index Value,Points Change,"
           "Change(%),Volume,Turnover (Rs. Cr.),P/E,P/B,Div Yield\n"
           "Nifty 50,18-12-2026,\"26,010.50\",26100.2,25950.1,26080.35,70.2,0.27,1,1,22,3.5,1.2\n"
           "Nifty Next 50,18-12-2026,70000,70100,69900,70050,1,0,1,1,1,1,1\n")
    c = nse_eod.parse_index_close(raw, date(2026, 12, 18))
    assert (c.open, c.high, c.low, c.close) == (26010.5, 26100.2, 25950.1, 26080.35)
    assert nse_eod.parse_index_close(raw, date(2026, 12, 18), "Nifty Bank") is None


def test_nifty50_history_comes_from_nse_index_files():
    from app.report.report import NIFTY

    feeds = FakeFeeds(nse_history=True)
    src = feeds.sources()

    def blocked(key, interval, rng=None):
        raise upstox.UpstoxError("HTTP Error 429: Too Many Requests")
    src.history = blocked
    candles = MemoryCandleStore()
    out = EveningJob(MemoryStore(), candles, today=feeds.today(), sources=src).run()
    assert out["sources"]["nifty50"] == "ok"
    assert len(candles.load(NIFTY, "1d")) >= 200



def test_stock_outside_the_universe_is_remembered_and_loaded_from_nse():
    # An open position outside the index (here INFY, left out of the list) has no bars. Opening it records it,
    # and the evening job then loads its history from NSE's daily files, never scanning it.
    import dataclasses
    from app.data.stored import StoredDataProvider

    feeds = FakeFeeds(nse_history=True)
    store, candles = MemoryStore(), MemoryCandleStore()
    with pytest.raises(ValueError, match="tonight's evening run"):
        StoredDataProvider(store, candles).history("INFY", "1d")
    assert store.extras() == ["INFY"]
    src = dataclasses.replace(feeds.sources(), index_list=lambda: [{"symbol": s, "isin": SYMS[s], "name": s, "sector": "IT"}
                                                                   for s in ("RELIANCE", "TCS")],
                              day_report=lambda d: nse_eod.DayReport({}, []))
    EveningJob(store, candles, today=feeds.today(), sources=src).run()
    _, rows = store.latest_scan()
    assert "INFY" not in {r["symbol"] for r in rows}
    bars = StoredDataProvider(store, candles).history("INFY", "1d", 250)
    assert len(bars) >= 200 and bars[-1].ts.astimezone(IST).date() == feeds.today()
    assert not any(c[0] == "INFY" and c[1] == "1d" for c in feeds.calls)  # NSE, not Upstox


def test_a_day_read_from_both_sources_is_one_candle(monkeypatch):
    from app.core.models import Candle
    from app.data import nse_eod, upstox

    day = lambda n, close, ts=None: Candle(ts=ts or nse_eod.day_start(date(2026, 12, n)), open=1, high=9, low=1, close=close, volume=5)
    midnight = lambda n: datetime(2026, 12, n, tzinfo=upstox.IST)
    store = MemoryCandleStore()
    # a file saved before the fix: Upstox's midnight bars beside NSE's of the same days, and one day only NSE has
    store.data[("INE1", "1d")] = [day(21, 4, midnight(21)), day(21, 8), day(22, 5, midnight(22)), day(22, 5), day(23, 6)]
    assert [(c.ts, c.close) for c in store.load("INE1", "1d")] == [(nse_eod.day_start(date(2026, 12, n)), x) for n, x in ((21, 4), (22, 5), (23, 6))]
    assert len(store.save("INE1", "1d", [day(23, 7)])) == len(store.data[("INE1", "1d")]) == 3 and store.load("INE1", "1d")[-1].close == 7
    row = ["2026-12-23T00:00:00+05:30", 1, 9, 1, 6, 5, 0]
    monkeypatch.setattr(upstox, "_get", lambda url, timeout: {"status": "success", "data": {"candles": [row]}})
    assert upstox.fetch_today("k", "1d")[0].ts == nse_eod.day_start(date(2026, 12, 23)) == upstox.fetch_range("k", "1d", date(2026, 12, 1), date(2026, 12, 24))[0].ts


def test_a_stock_without_stored_candles_is_read_from_upstox():
    from app.data import upstox
    from app.data.stored import StoredDataProvider
    from app.data.simulated import SimulatedDataProvider

    asked, down = [], []

    def fetch(key, interval):
        asked.append((key, interval))
        if down:
            raise upstox.UpstoxError("HTTP Error 429")
        return SimulatedDataProvider().history("X", interval, 300)
    store, candles = MemoryStore(), MemoryCandleStore()
    store.save_instrument("INE1", symbol="SMALL")
    p = StoredDataProvider(store, candles, fetch=fetch)
    assert len(p.history("SMALL", "1d", 250)) == 250 and p.history("SMALL", "1h") and p.history("small", "1d", 10)
    assert asked == [("NSE_EQ|INE1", "1d"), ("NSE_EQ|INE1", "1h")]  # kept for a few minutes
    assert store.extras() == ["SMALL"] and not candles.load("INE1", "1d")
    down.append(1)
    store.save_instrument("INE2", symbol="OTHER")
    for _ in range(2):
        with pytest.raises(ValueError, match="tonight's evening run"):
            p.history("OTHER", "1d")
    assert len(asked) == 3  # a failure is kept too, so an open chart doesn't hammer Upstox
    with pytest.raises(ValueError):
        StoredDataProvider(store, candles, remember_missing=False, fetch=fetch).history("SMALL", "1d")


@pytest.mark.parametrize("interval", ["1w", "1d", "4h"])
def test_a_chart_without_candles_says_why(interval):
    from fastapi.testclient import TestClient
    from app.api import deps
    from app.data.stored import StoredDataProvider
    from app.main import app

    before = dict(app.dependency_overrides)
    app.dependency_overrides[deps.data_provider] = lambda: StoredDataProvider(MemoryStore(), MemoryCandleStore())
    try:
        r = TestClient(app).post("/api/analysis", json={"symbol": "NOPE", "interval": interval})
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(before)
    assert r.status_code == 400 and "stored" in r.json()["detail"]


def test_evening_job_provider_does_not_remember_missing_stocks():
    from app.data.stored import StoredDataProvider

    store = MemoryStore()
    with pytest.raises(ValueError):
        StoredDataProvider(store, MemoryCandleStore(), remember_missing=False).history("NOPE", "1d")
    assert store.extras() == []


def test_extra_stock_isin_found_when_today_has_no_bhavcopy():
    # Weekend run: no bhavcopy today and nothing stored. The ISIN comes from the Upstox master by symbol, else from
    # the latest bhavcopy of the past week.
    import dataclasses

    feeds = FakeFeeds()
    store = MemoryStore()
    src = dataclasses.replace(feeds.sources(), bhavcopy=lambda d: {},
                              upstox_master=lambda: {"INE0NEW01011": {"upstox_key": "NSE_EQ|INE0NEW01011", "upstox_symbol": "NEWCO"}})
    job = EveningJob(store, MemoryCandleStore(), today=date(2026, 12, 20), sources=src)
    assert job._isin_for("NEWCO") == "INE0NEW01011"
    friday = date(2026, 12, 18)
    src2 = dataclasses.replace(src, upstox_master=lambda: {},
                               bhavcopy=lambda d: {"OLDCO": nse_eod.BhavRow("OLDCO", "INE0OLD01011", "EQ", bar(friday, 100), 1e9)}
                               if d == friday else {})
    job2 = EveningJob(store, MemoryCandleStore(), today=date(2026, 12, 20), sources=src2)
    assert job2._isin_for("OLDCO") == "INE0OLD01011" and job2._isin_for("NOPE") is None


def test_results_calendar_outage_raises_no_data_alert():
    import dataclasses

    feeds = FakeFeeds()

    def refused(names=None):
        raise nse_eod.NseError("nseindia.com/api/event-calendar: HTTP Error 403: Forbidden")
    src = dataclasses.replace(feeds.sources(), results=refused)
    store = MemoryStore()
    out = EveningJob(store, MemoryCandleStore(), today=feeds.today(), sources=src).run()
    assert out["sources"]["results_calendar"].startswith("not checked")
    assert not any("results_calendar" in a["body"] for a in store.alerts() if a["kind"] == "data")  # the badge says "Results date not checked" instead


def test_quotes_route_maps_symbols_through_isin(monkeypatch):
    from app.api import cloud_routes

    client, _ = make_app(require=False)
    STORE.save_instrument("INE002A01018", symbol="RELIANCE")
    cloud_routes._quotes.clear()
    seen = []

    def fake_ltp(keys):
        seen.append(keys)
        return {"NSE_EQ|INE002A01018": {"ltp": 1250.5, "prev_close": 1250.0}}
    monkeypatch.setattr(upstox, "ltp", fake_ltp)
    got = client.get("/api/quotes", params={"symbols": "reliance,NOPE"}).json()["quotes"]
    assert got == [{"symbol": "RELIANCE", "ltp": 1250.5, "change_pct": 0.04}] and seen == [["NSE_EQ|INE002A01018"]]
    client.get("/api/quotes", params={"symbols": "RELIANCE"})
    assert len(seen) == 1  # served from the 10-second cache

    def down(keys):
        raise upstox.UpstoxError("HTTP Error 401: Invalid token")
    monkeypatch.setattr(upstox, "ltp", down)
    cloud_routes._quotes.clear()
    assert client.get("/api/quotes", params={"symbols": "RELIANCE"}).status_code == 503


def test_upstox_ltp_parses_quotes(monkeypatch):
    monkeypatch.setattr(upstox, "MIN_GAP_S", 0)
    monkeypatch.setattr(upstox, "_get", lambda url, timeout: {"status": "success", "data": {
        "NSE_EQ:RELIANCE": {"last_price": 1250.5, "instrument_token": "NSE_EQ|INE002A01018", "ltq": 1, "volume": 9, "cp": 1240.0}}})
    assert upstox.ltp(["NSE_EQ|INE002A01018"]) == {"NSE_EQ|INE002A01018": {"ltp": 1250.5, "prev_close": 1240.0}}
