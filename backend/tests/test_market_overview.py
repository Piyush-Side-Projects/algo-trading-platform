"""The Dashboard tab: breadth, index closes and the evening run."""
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.backtest.store import BundleStore, get_bundle_store
from app.cloud.candles import MemoryCandleStore
from app.core.models import Candle
from app.data import nse_eod
from app.main import app
from app.market import overview

LAST = date(2026, 12, 24)


def weekdays(n: int) -> list[date]:
    out, d = [], LAST
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d -= timedelta(days=1)
    return out[::-1]


def iso(days: list[date]) -> list[str]:
    return [d.isoformat() for d in days]


def candle(d: date, close: float) -> Candle:
    ts = datetime(d.year, d.month, d.day, 3, 45, tzinfo=timezone.utc)
    return Candle(ts=ts, open=close, high=close, low=close, close=close, volume=1)


def test_breadth_counts_each_session():
    days = iso(weekdays(300))
    rising, falling = [100.0 + i for i in range(300)], [500.0 - i for i in range(300)]
    got, b = overview.breadth([(days, rising), (days, rising), (days, rising), (days, falling)])
    assert got == days[-overview.SESSIONS:]
    assert b["above50"][-1] == 75 and b["above200"][-1] == 75
    assert (b["up"][-1], b["down"][-1], b["highs"][-1], b["lows"][-1]) == (3, 1, 3, 1)
    assert b["above50"][0] == 75 and b["above200"][0] is None  # the 50th close is there, the 200th not yet
    assert b["highs"][199] is None and b["highs"][200] == 3  # the 250th close is the first with a year behind it


def test_a_flat_price_is_neither_up_nor_a_new_high():
    days = iso(weekdays(260))
    _, b = overview.breadth([(days, [100.0] * 260)])
    assert (b["up"][-1], b["down"][-1], b["highs"][-1], b["lows"][-1], b["above50"][-1]) == (0, 0, 0, 0, 0)


def test_an_evening_with_prices_missing_is_left_out():
    days = iso(weekdays(60))
    full, late = (days, [100.0] * 60), (days[:-1], [100.0] * 59)
    assert overview.breadth([full] * 8 + [late] * 2)[0][-1] == days[-2]
    assert overview.breadth([full] * 19 + [late])[0][-1] == days[-1]


@pytest.mark.parametrize("last, above200, kind", [(110, 50.0, "strong"), (110, 49.9, "choppy"), (90, 60.0, "choppy"), (90, 20.0, "weak")])
def test_market_state(last, above200, kind):
    assert overview.market_state([100.0] * 49 + [last], above200)["kind"] == kind


def test_market_state_unknown_without_enough_closes():
    assert overview.market_state([100.0] * 49, 60.0) is None
    assert overview.market_state([100.0] * 50, None) is None


def test_index_days_are_read_once_and_vix_gaps_filled():
    bundles, days, asked = BundleStore(), weekdays(5), []

    def fetch(d):
        asked.append(d)
        if d == days[-1]:
            raise nse_eod.NotPublished("not yet")
        return {"nifty50": 100.0, "niftyoilgas": 7.0} | ({"indiavix": 14.0} if d != days[1] else {})

    closes, note = overview.read_closes(bundles, iso(days), fetch, vix=lambda: [candle(days[1], 15.0), candle(days[2], 99.0)])
    assert sorted(asked) == days and "4 of 5 days" in note
    assert closes["oilgas"][days[0].isoformat()] == 7.0
    assert closes["vix"][days[1].isoformat()] == 15.0 and closes["vix"][days[2].isoformat()] == 14.0  # NSE's own close wins
    asked.clear()
    overview.read_closes(bundles, iso(days), fetch)
    assert asked == [days[-1]]  # only the one that was not out yet


def test_stops_asking_nse_after_failures():
    asked = []

    def fetch(d):
        asked.append(d)
        raise nse_eod.NseError("403")

    _, note = overview.read_closes(BundleStore(), iso(weekdays(200)), fetch)
    assert len(asked) <= overview.GIVE_UP + overview.WORKERS and "403" in note


def test_run_and_route():
    candles, bundles, days = MemoryCandleStore(), BundleStore(), weekdays(260)
    for k in ("A", "B"):
        candles.save(k, "1d", [candle(d, 100 + i) for i, d in enumerate(days)])
    app.dependency_overrides[get_bundle_store] = lambda: bundles
    try:
        client = TestClient(app)
        assert client.get("/api/market").json()["as_of"] is None
        at = {d: i for i, d in enumerate(days)}
        out = overview.run(["A", "B", "NOPRICES"], candles, bundles, fetch=lambda d: {"nifty50": 1000.0 + at[d], "indiavix": 13.0})
        assert out["state"] == "strong" and out["stocks"] == 2
        r = client.get("/api/market").json()
    finally:
        app.dependency_overrides.pop(get_bundle_store)
    assert r["as_of"] == LAST.isoformat() and [x["key"] for x in r["indexes"]] == ["nifty50"]  # an index without closes is left out
    n = len(r["days"])
    assert n == overview.SESSIONS == len(r["vix"]) == len(r["indexes"][0]["closes"]) and all(len(v) == n for v in r["breadth"].values())


def test_no_prices_yet_stores_nothing():
    bundles = BundleStore()
    assert "skipped" in overview.run(["A"], MemoryCandleStore(), bundles)
    assert bundles.load(overview.BUNDLE) is None
