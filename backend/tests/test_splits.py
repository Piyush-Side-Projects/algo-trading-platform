"""Splits and bonuses are taken out of stored prices, whoever sent them, and only once."""
from datetime import date, datetime, timedelta

import pytest

from app.backtest.store import BundleStore
from app.cloud.candles import MemoryCandleStore
from app.cloud.store import MemoryStore
from app.core.models import Candle
from app.data import nse_eod, splits
from app.data.nse_eod import IST
from app.jobs import backtest
from app.jobs.evening import EveningJob, Sources
from app.picks import exits

DAY = date(2027, 1, 13)
HEAD = "SERIES,SYMBOL,SECURITY,RECORD_DT,BC_STRT_DT,BC_END_DT,EX_DT,ND_STRT_DT,ND_END_DT,PURPOSE\n"
PRICES = "MKT,SERIES,SYMBOL,SECURITY,PREV_CL_PR,OPEN_PRICE,HIGH_PRICE\n"


def days_to(end: date, n: int) -> list[date]:
    out = []
    while len(out) < n:
        if end.weekday() < 5:
            out.append(end)
        end -= timedelta(days=1)
    return out[::-1]


def bar(d: date, price: float, hour: int = 9) -> Candle:
    return Candle(ts=datetime(d.year, d.month, d.day, hour, 15, tzinfo=IST), open=price, high=price * 1.01, low=price * 0.99, close=price, volume=1000)


def series(factor: float, after: int = 5, n: int = 60, hours=(9,)) -> list[Candle]:
    """100 before DAY, 100 x factor from it on: prices as they were traded."""
    end = DAY + timedelta(days=0)
    before = days_to(end - timedelta(days=1), n)
    later = [d for d in (end + timedelta(days=i) for i in range(20)) if d.weekday() < 5][:after]
    return [bar(d, 100, h) for d in before for h in hours] + [bar(d, 100 * factor, h) for d in later for h in hours]


def closes(candles):
    return {round(c.close, 1) for c in candles}


def test_reads_every_way_nse_writes_them():
    rows = [("EQ", "ONE", "13/01/2027", "BONUS 1:1"), ("EQ", "FIVE", "2027-01-13", "FV SPLT FRM RS 5 TO RE 1"), ("BE", "FIFTH", "2027-01-13", "BONUS 1:5"),
            ("EQ", "BOTH", "2027-01-13", "BONUS 1:1"), ("EQ", "BOTH", "2027-01-13", "FVSPLT FRM RS 10 TO RS 5"), ("EQ", "GLUED", "2027-01-13", "FV SPLT FRMRS 10 TO 2"),
            ("EQ", "LATER", "2027-01-20", "BONUS 1:1"), ("EQ", "DIV", "2027-01-13", "INTDIV RS 5 SPLDIV RS 2"), ("EQ", "PREF", "2027-01-13", "SCH AGMT-BONUS NCRPS 4:1"),
            ("EQ", "GONE", "2027-01-13", "DEMERGER"), ("GB", "BOND", "2027-01-13", "BONUS 1:1")]
    actions = HEAD + "".join(f"{s},{sym},X,{d},,,{d},,,{why}\n" for s, sym, d, why in rows)
    prices = PRICES + "".join(f"N,{'BE' if sym == 'FIFTH' else 'EQ'},{sym},X,100,50,51\n" for sym in dict.fromkeys(r[1] for r in rows))
    got = nse_eod.parse_splits(actions, prices, DAY)
    assert {s: f for s, (f, _) in got.items()} == pytest.approx({"ONE": 0.5, "FIVE": 0.2, "FIFTH": 5 / 6, "BOTH": 0.25, "GLUED": 0.2}, abs=1e-5)
    assert got["ONE"][1] == 0.5


def test_the_past_is_in_the_file():
    known = splits.load(BundleStore())
    assert known["VRLLOG"] == [("2025-08-14", 0.5, 0.5021)]
    assert [f for _, f, _ in known["KMEW"]] == [0.5, 0.2]
    assert all(0 < f < 1 and 0.75 < gap / f < 1.3 for events in known.values() for _, f, gap in events)


@pytest.mark.parametrize("factor", [0.5, 0.2, 5 / 6, 10 / 11])
@pytest.mark.parametrize("hours", [(9,), (9, 10, 11)])
def test_taken_out_once_and_never_twice(factor, hours):
    events, raw = [(DAY.isoformat(), factor, factor)], series(factor, hours=hours)
    right = splits.fix(raw, events)
    assert closes(right) == {round(100 * factor, 1)}
    assert right[0].volume == round(1000 / factor) and right[-1] == raw[-1]
    assert splits.fix(right, events) is right  # also what Upstox sends when it is adjusted already
    assert closes(splits.unadjusted(raw, events)) == {round(100 * factor, 1)}


def test_a_real_fall_beside_a_split_stays():
    fell = splits.fix(series(0.5), [(DAY.isoformat(), 0.5, 0.45)])  # NSE: 10% down on the day apart from the bonus
    assert closes(fell) == {50.0}
    adjusted = [bar(c.ts.astimezone(IST).date(), 50 if c.ts.astimezone(IST).date() < DAY else 45) for c in series(0.5)]
    assert splits.fix(adjusted, [(DAY.isoformat(), 0.5, 0.45)]) is adjusted


@pytest.mark.parametrize("factor", [0.5, 10 / 11])
def test_new_bars_that_come_adjusted_correct_the_old_ones(factor):
    events, raw = [(DAY.isoformat(), factor, factor)], series(factor)
    old, fresh = raw[:-5], splits.fix(raw, events)[-9:]  # Upstox's last days: four from before the split
    assert closes(splits.join(old, fresh, events)) == {round(100 * factor, 1)}
    assert closes(splits.join(old, raw[-9:], events)) == {round(100 * factor, 1)}
    if factor == 0.5:  # and a series that was put together wrongly before this existed
        assert closes(splits.fix([*old[:-4], *fresh], events)) == {50.0}


def test_reads_on_from_the_last_day_and_again_after_a_failure():
    b, down, asked = BundleStore(), {date(2026, 12, 30)}, []

    def report(d):
        asked.append(d)
        if d in down:
            raise nse_eod.NseError("down")
        if d == date(2027, 1, 1):
            raise nse_eod.NotPublished("holiday")
        return nse_eod.DayReport({}, [], {"NEW": (0.5, 0.5)} if d == date(2026, 12, 31) else {})

    assert splits.update(b, date(2027, 1, 4), report).startswith("not read") and "NEW" not in splits.load(b)
    down.clear()
    asked.clear()
    assert splits.update(b, date(2027, 1, 4), report) == "ok" and asked[0] == date(2026, 12, 30)
    assert splits.load(b)["NEW"] == [["2026-12-31", 0.5, 0.5]] or splits.load(b)["NEW"] == [("2026-12-31", 0.5, 0.5)]
    asked.clear()
    assert splits.update(b, date(2027, 1, 4), report) == "ok" and asked == []


def job(candles, history, today, new=None, events=None):
    j = EveningJob(MemoryStore(), candles, today=today, sources=Sources(history=history))
    j.bhav, j.notes["bhavcopy"] = {"A": nse_eod.BhavRow("A", "INE1", "EQ", new, 1e9)} if new else {}, "ok"
    j.splits = {"A": events or []}
    return j


C = {"symbol": "A", "isin": "INE1"}


@pytest.mark.parametrize("factor", [0.5, 5 / 6])
def test_the_evening_job_corrects_stored_prices(factor):
    raw, events, asked = series(factor, after=1, n=600), [(DAY.isoformat(), factor, factor)], []
    cs = MemoryCandleStore()
    cs.save("INE1", "1d", raw[:-1])
    hist = lambda *a: asked.append(a) or raw
    job(cs, hist, DAY, raw[-1], events).update_daily(C)
    assert closes(cs.load("INE1", "1d")) == {round(100 * factor, 1)} and len(cs.load("INE1", "1d")) == 601 and not asked
    cs.save("INE1", "1d", raw, replace=True)  # stored wrongly long ago, no new bar tonight
    j = job(cs, hist, DAY, None, events)
    j.update_daily(C)
    assert closes(cs.load("INE1", "1d")) == {round(100 * factor, 1)}
    cs.save("INE1", "1h", raw[:-1])
    j.src.history = lambda *a: splits.fix(raw, events)[-4:]
    j.update_hourly(C, None)
    assert closes(cs.load("INE1", "1h")) == {round(100 * factor, 1)}


def test_a_new_stock_whose_history_comes_unadjusted():
    raw, cs = series(0.5), MemoryCandleStore()
    job(cs, lambda *a: raw, DAY, None, [(DAY.isoformat(), 0.5, 0.5)]).first_history([C])
    assert closes(cs.load("INE1", "1d")) == {50.0}


def test_the_test_tab_uses_the_same_prices():
    raw, events, asked = series(0.5), [(DAY.isoformat(), 0.5, 0.5)], []
    cs = MemoryCandleStore()
    cs.save("INE1", "1d", splits.fix(raw, events))
    cs.save("INE1", f"1d-{backtest.signals.HISTORY_YEARS}y", raw)
    h = backtest.LongHistory(cs, DAY + timedelta(days=10), lambda *a: asked.append(a) or raw, {"INE1": events})
    assert closes(h.load("INE1")) == {50.0} and not asked
    cs.data.pop(("INE1", h.name))
    assert closes(h.load("INE1")) == {50.0} and closes(h.load("INE1")) == {50.0} and len(asked) == 1


@pytest.mark.parametrize("factor", [0.5, 5 / 6, 10 / 11])
def test_a_held_share_is_not_sold_because_of_a_bonus(factor):
    events = [(DAY.isoformat(), factor, factor)]
    opened = days_to(DAY - timedelta(days=1), 20)[0]
    plan = exits.plan_for("A", 100, "strong").model_copy(update={"id": "p"})
    c = splits.fix(series(factor), events)
    call = exits.manage(plan, c, opened, 10, 10, 100, c[-1].close, 0.2, splits.since(events, opened))
    assert call.action == "hold" and call.stop == pytest.approx(plan.stop * factor, abs=0.02)
    assert splits.since(events, DAY) == 1  # bought on the day: paid the new price
