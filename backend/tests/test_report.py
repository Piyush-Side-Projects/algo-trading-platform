from datetime import date, datetime, timedelta, timezone

from app.core.models import Candle
from app.report.report import NIFTY, build_report, cagr_pct, equity_curve, judge_call, max_drawdown_pct, scorecard, sectors
from app.risk.psychology import ExitFill, TradeRecord

IST = timezone(timedelta(hours=5, minutes=30))


def at(d: date) -> datetime:
    return datetime(d.year, d.month, d.day, 10, 0, tzinfo=IST)


def bars(start: date, closes: list[float], lows=None, highs=None) -> list[Candle]:
    out = []
    for i, c in enumerate(closes):
        d = start + timedelta(days=i)
        lo = lows[i] if lows else c
        hi = highs[i] if highs else c
        out.append(Candle(ts=at(d), open=c, high=hi, low=lo, close=c, volume=1))
    return out


D0 = date(2026, 1, 1)


def rec(sym, d, qty, price, exits=()):
    return TradeRecord(plan_id=sym, symbol=sym, planned_entry=price, planned_stop=price * 0.9, planned_targets=[price * 1.2],
                       created_at=at(d), status="closed" if exits else "open", fill_price=price, opened_at=at(d), quantity=qty,
                       exits=[ExitFill(ts=at(x[0]), price=x[1], quantity=x[2], reason=None, r=0) for x in exits])


def test_equity_curve_cash_plus_shares():
    closes = {"A": {D0 + timedelta(days=i): 100 + 10 * i for i in range(4)}}
    r = rec("A", D0, 10, 100, exits=[(D0 + timedelta(days=2), 120, 10)])
    curve = equity_curve([r], 10_000, lambda s: closes[s], [D0 + timedelta(days=i) for i in range(4)])
    assert [v for _, v in curve] == [10_000, 10_100, 10_200, 10_200]


def test_drawdown_and_cagr():
    assert max_drawdown_pct([100, 120, 90, 130]) == -25.0
    assert cagr_pct(100, 110, 10) is None  # too short to annualise
    assert cagr_pct(100, 121, 730) == 10.0


def test_call_hit_miss_open():
    call = {"symbol": "A", "as_of": "2026-01-01", "entry": 100, "stop": 95, "t1": 110}
    assert judge_call(call, bars(D0, [100, 104, 111], highs=[100, 104, 111])).outcome == "hit"
    assert judge_call(call, bars(D0, [100, 96, 94], lows=[100, 96, 94])).outcome == "miss"
    # stop and target on the same day: counted as a miss
    assert judge_call(call, bars(D0, [100, 100], lows=[100, 94], highs=[100, 112])).outcome == "miss"
    assert judge_call(call, bars(D0, [100, 101])).outcome == "open"
    assert judge_call(call, []).setup == "seven_stage" and judge_call({**call, "model": "strong"}, []).setup == "strong"
    sc = scorecard([call, {**call, "symbol": "B"}, {**call, "symbol": "C"}],
                   lambda s: {"A": bars(D0, [100, 111], highs=[100, 111]), "B": bars(D0, [100, 94], lows=[100, 94]),
                              "C": bars(D0, [100, 101])}[s])
    assert (sc.hits, sc.misses, sc.open, sc.hit_rate_pct, sc.miss_rate_pct) == (1, 1, 1, 50.0, 50.0)


def test_sectors_group_and_share():
    out = sectors([("A", 600), ("B", 300), ("C", 100)], {"A": "Banks", "B": "Banks", "C": None}.get)
    assert [(s.sector, s.pct) for s in out] == [("Banks", 90.0), ("Unclassified", 10.0)]


def test_build_report_empty_and_alpha():
    empty = build_report(records=[], app_unrealised=0, app_positions=[], kite=None,
                         history=lambda s: [], calls=[], sector_of=lambda s: None)
    assert empty.curve == [] and empty.metrics.cagr_pct is None and empty.scorecard.hit_rate_pct is None and empty.notes
    assert empty.metrics.portfolio_value is None  # nothing assumed while Kite is not connected
    n = 60
    hist = {NIFTY: bars(D0, [100 + i * 0.1 for i in range(n)]), "A": bars(D0, [100 + i for i in range(n)])}
    r = build_report(records=[rec("A", D0, 100, 100)], app_unrealised=5900, app_positions=[("A", 15900)],
                     kite={"holdings": [], "value": 105_900}, history=lambda s: hist[s], calls=[], sector_of=lambda s: "IT")
    m = r.metrics
    assert m.portfolio_return_pct == 5.9 and m.nifty_return_pct == 5.9 and m.alpha_pct == 0.0
    assert m.max_drawdown_pct == 0.0 and m.cagr_pct is not None and r.curve[0].portfolio == 100.0
