"""The Test tab: same calls as the live scan with no later prices, fills and exits, charges, metrics, warnings, the job."""
from __future__ import annotations

import json
import math
import random
import time
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.analysis.pipeline import AnalysisRequest, build_analysis, build_decision
from app.analysis.range_liquidity import LiquidityRankParams
from app.analysis.resample import STEP, weekly
from app.analysis.seven_stage import StageParams
from app.analysis.ote import RuleTweaks
from app.backtest import avoid, calm, footprints, lab, rallies, regimes, report, results, setups, signals, stay, strong, value_test, volume_test
from app.backtest.charges import buy_charges, sell_charges
from app.backtest.rules import BUYS, BY_KEY, CALLED, COMBOS, EXITS, RuleSet, breakout
from app.backtest.report import months_back, run_test
from app.backtest.simulate import Care, simulate
from app.backtest.store import BundleStore, get_bundle_store
from app.calls.sizing import buy_order
from app.cloud.candles import MemoryCandleStore
from app.cloud.store import MemoryStore
from app.config import settings
from app.core.models import Candle
from app.data import nse_eod, upstox
from app.jobs import backtest as job
from app.main import app
from app.report.report import NIFTY
from app.risk.rules import RiskParams
from app.scan.scanner import classify

IST = timezone(timedelta(hours=5, minutes=30))
FLAT = RiskParams(live_rollout=0, risk_pct=1, max_position_pct=100)


def weekdays(n: int, end: date = date(2026, 12, 23)) -> list[date]:
    out, d = [], end
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d -= timedelta(days=1)
    return out[::-1]


def walk(seed: int, n: int = 520) -> list[Candle]:
    r, out = random.Random(seed), []
    p, mu, m = r.uniform(200, 2500), 0.001, 0.0
    v = r.uniform(0.009, 0.02)
    for d in weekdays(n):
        if r.random() < 0.04:
            mu = r.choice([0.0035, 0.002, 0, -0.0025])
        m = 0.15 * m + r.gauss(0, v)
        o, c = p * (1 + r.gauss(0, v / 5)), p * math.exp(mu + m)
        h, lo = max(o, c) * (1 + abs(r.gauss(0, v / 2))), min(o, c) * (1 - abs(r.gauss(0, v / 2)))
        out.append(Candle(ts=datetime(d.year, d.month, d.day, 9, 15, tzinfo=IST).astimezone(timezone.utc), open=round(o, 2), high=round(h, 2),
                          low=round(lo, 2), close=round(c, 2), volume=int(r.uniform(0.6, 1.8) * 9e8 / p)))
        p = c
    return out


# ---------- the calls ----------

def as_read(res) -> dict:
    return res.seven_stage.current.model_dump(exclude={"id", "ote_id"})


def test_fast_path_gives_the_same_call_as_the_full_analysis():
    """build_decision against build_analysis. Looser stages, on days picked because they give buy calls, plus others."""
    req = AnalysisRequest(symbol="X", seven_stage=StageParams(bias_votes=2, min_rr=1.5, require_open_side=0),
                          liquidity_rank=LiquidityRankParams(trap_external=0))
    picked = {13: [376], 46: [483], 73: [472], 78: [344], 81: [420], 155: [493, 494]}
    actions = set()
    for seed, days in picked.items():
        daily = walk(seed)
        for t in days + list(range(300, 520, 37)):
            known = daily[t - 249:t + 1]
            htf = ("1w", weekly(daily[:t + 1]), STEP["1w"])
            fast, full = build_decision("X", "1d", known, req, htf), build_analysis("X", "1d", known, req, htf)
            assert [(e.kind, e.direction, e.index) for e in fast.external.events] == [(e.kind, e.direction, e.index) for e in full.external.events]
            assert fast.external.swings == full.external.swings
            if fast.seven_stage is None:
                assert classify(full)["list"] in ("universe", "basing") and t not in days
                continue
            assert classify(fast) == classify(full)
            assert buy_order(fast) == buy_order(full)
            # the replay only keeps the recent sweeps, so the current setup has another id
            assert as_read(fast) == as_read(full)
            assert (fast.zone_read and fast.zone_read.hold_buy) == (full.zone_read and full.zone_read.hold_buy)
            actions.add(buy_order(fast)["action"])
    assert {"buy", "limit"} <= actions


def test_later_candles_never_change_a_past_call():
    daily = walk(4)
    cut = 430
    since = signals.ist_day(daily[cut - 160])
    short, long = (signals.refresh_bars(signals.blank("X"), d) for d in (daily[:cut], daily))
    signals.fill(short, daily[:cut], since)
    signals.fill(long, daily, since)
    assert short["events"] == {d: v for d, v in long["events"].items() if d in short["days"]}
    for name, kept in short["rules"].items():
        assert kept["signals"] == {d: v for d, v in long["rules"][name]["signals"].items() if d in short["days"]}
    assert short["rules"]["breakout"]["signals"]
    assert short["events"]


def test_a_changed_history_is_worked_out_again():
    daily = walk(5)
    e = signals.refresh_bars(signals.blank("X"), daily[:-1])
    signals.fill(e, daily[:-1], signals.ist_day(daily[-6]))
    assert len(e["done"]) == 5
    assert len(signals.refresh_bars(e, daily)["done"]) == 5  # one more day: kept
    halved = [c.model_copy(update={k: getattr(c, k) / 2 for k in ("open", "high", "low", "close")}) for c in daily]
    assert signals.refresh_bars(e, halved)["done"] == []  # split-adjusted history: start over


def test_a_stock_under_the_filters_does_not_end_the_run():
    """fill() returns False only when time ran out; the job stops there and leaves the other stocks for the next run."""
    daily = [c.model_copy(update={"volume": 10}) for c in walk(5)]
    e = signals.refresh_bars(signals.blank("X"), daily)
    assert signals.fill(e, daily, signals.ist_day(daily[-5]))
    assert e["thin"] and sorted(e["thin"]) == e["done"]
    assert not signals.fill(signals.refresh_bars(signals.blank("X"), daily), daily, signals.ist_day(daily[-5]), stop=lambda: True)


# ---------- the replay ----------

def stock(bars: list[tuple], sigs: dict[int, list], events: dict[int, list] | None = None, sym: str = "X") -> tuple[dict, list[str]]:
    days = [d.isoformat() for d in weekdays(len(bars))]
    e = signals.blank(sym)
    e.update(first=days[0], days=days, o=[b[0] for b in bars], h=[b[1] for b in bars], l=[b[2] for b in bars], c=[b[3] for b in bars],
             signals={days[i]: s for i, s in sigs.items()}, events={days[i]: v for i, v in (events or {}).items()})
    return e, days


LIMIT = ["limit", 100.0, 95.0, 110.0, 120.0, "s1"]
IDLE = (105, 106, 104, 105)


def test_limit_buy_t1_half_then_final_with_charges():
    s, days = stock([IDLE, (102, 103, 99, 101), (103, 111, 102, 110), (112, 121, 111, 119)], {0: LIMIT})
    r = simulate([s], days, 100_000, FLAT)
    t = r.trades[0]
    assert (t.opened, t.entry, t.shares) == (days[1], 100.0, 200)  # 1% of 1 lakh / 5 a share
    assert [(x["shares"], x["price"], x["reason"]) for x in t.exits] == [(100, 110.0, "t1"), (100, 120.0, "target")]
    ch = buy_charges(20_000).total + sell_charges(11_000).total + sell_charges(12_000).total
    assert r.charges.total == pytest.approx(ch)
    assert r.curve[-1][1] == pytest.approx(100_000 + 3_000 - ch, abs=0.01)


def test_limit_not_reached_and_gap_below_the_stop_are_not_bought():
    s, days = stock([IDLE, (105, 107, 101, 106)], {0: LIMIT})
    r = simulate([s], days, 100_000, FLAT)
    assert (r.trades, r.calls, r.unfilled) == ([], 1, 1)
    s, days = stock([IDLE, (94, 96, 90, 95)], {0: LIMIT})
    assert simulate([s], days, 100_000, FLAT).trades == []


def test_stop_wins_over_target_in_one_candle_and_gaps_fill_at_the_open():
    s, days = stock([IDLE, (102, 103, 99, 101), (101, 125, 94, 120)], {0: LIMIT})
    t = simulate([s], days, 100_000, FLAT).trades[0]
    assert (t.reason, t.exits[0]["price"]) == ("stop", 95.0)
    s, days = stock([IDLE, (102, 103, 99, 101), (90, 92, 88, 91)], {0: LIMIT})
    assert simulate([s], days, 100_000, FLAT).trades[0].exits[0]["price"] == 90


def test_same_day_high_is_not_counted_after_an_intraday_fill():
    s, days = stock([IDLE, (108, 125, 99, 101)], {0: LIMIT})
    t = simulate([s], days, 100_000, FLAT).trades[0]
    assert t.exits == [] and not t.t1_hit


def test_breakeven_trail_and_choch_exits():
    after_t1 = [IDLE, (102, 103, 99, 101), (103, 111, 102, 110)]
    s, days = stock([*after_t1, (108, 109, 99, 100)], {0: LIMIT})
    t = simulate([s], days, 100_000, FLAT).trades[0]
    assert (t.reason, t.exits[-1]["price"]) == ("breakeven", 100.0)
    bars = [*after_t1, (110, 115, 109, 114), (113, 114, 105, 106)]
    s, days = stock(bars, {0: LIMIT}, {3: ["bos", 108.0, weekdays(5)[2].isoformat()]})
    t = simulate([s], days, 100_000, FLAT).trades[0]
    assert (t.reason, t.exits[-1]["price"]) == ("trail", 107.95)
    s, days = stock([IDLE, (102, 103, 99, 101), (101, 104, 100, 102), (103, 104, 102, 103)], {0: LIMIT}, {2: ["choch"]})
    t = simulate([s], days, 100_000, FLAT).trades[0]
    assert (t.reason, t.closed, t.exits[0]["price"]) == ("choch", days[3], 103)


def test_exits_agree_with_the_live_management_call():
    """The same plan and candles through calls/manage.py: same exit reason and the same stop in force."""
    from types import SimpleNamespace as N

    from app.calls.manage import manage_position
    from app.risk.management import ManagementRules, TargetLeg, TradePlan
    plan = TradePlan(symbol="X", entry=100, stop=95, rules=ManagementRules(stop_mode="trail_structure"),
                     targets=[TargetLeg(price=110, close_pct=50), TargetLeg(price=120, close_pct=100)])
    seen = set()
    for seed in range(60):
        r = random.Random(seed)
        bars, p = [IDLE, (101, 102, 99, 101)], 101.0
        for _ in range(25):
            o = p + r.gauss(0, 0.5)
            c = o + r.gauss(0.2, 2)
            bars.append((o, max(o, c) + r.random(), min(o, c) - r.random(), c))
            p = c
        days = weekdays(len(bars))
        ev, live, swings = {}, [], []
        for k in range(4, len(bars), 5):
            low = min(b[2] for b in bars[k - 2:k + 1])
            swings.append(N(kind="low", index=k - 1, price=low, confirmed_index=k))
            kind = "CHoCH" if r.random() < 0.15 else "BOS"
            live.append(N(kind=kind, index=k, direction="bearish" if kind == "CHoCH" else "bullish"))
            ev[k] = ["choch"] if kind == "CHoCH" else ["bos", low, days[k - 1].isoformat()]
        s, iso = stock(bars, {0: LIMIT}, ev)
        t = simulate([s], iso, 100_000, FLAT).trades[0]
        candles = [Candle(ts=datetime(d.year, d.month, d.day, 4, tzinfo=timezone.utc), open=b[0], high=b[1], low=b[2], close=b[3], volume=1)
                   for d, b in zip(days, bars)]
        call = manage_position(plan, candles, 1, 100, 200, 100, bars[-1][3], swings, live)
        ours = {"stop": "stop", "breakeven": "stop", "trail": "stop", "target": "target", "choch": "opposing_choch", None: None}[t.reason]
        if call.exit_reason == "opposing_choch" and t.reason is None:
            assert t.exit_next_open  # the sign came on the last candle: the sale is at the next open
        else:
            assert ours == (call.exit_reason if call.action == "exit" else None)
        assert t.stop == pytest.approx(call.stop, abs=0.01)
        seen.add(t.reason)
    assert {"stop", "target", "choch"} <= seen


def test_cash_is_never_overspent_and_a_setup_is_bought_once():
    a, days = stock([IDLE, (102, 103, 99, 101), (101, 103, 100, 102)], {0: LIMIT, 1: LIMIT}, sym="A")
    b, _ = stock([IDLE, (102, 103, 99, 101), (101, 103, 100, 102)], {0: LIMIT}, sym="B")
    tight = ["limit", 100.0, 99.5, 101.0, 104.0, "s1"]
    a["signals"] = {d: tight for d in a["signals"]}
    r = simulate([a, b], days, 100_000, FLAT)
    assert sum(t.entry * t.shares + buy_charges(t.entry * t.shares).total for t in r.trades) <= 100_000
    assert [t.symbol for t in r.trades] == ["A"] and r.no_money == 1


def test_new_trades_a_day_limit():
    many = [stock([IDLE, (102, 103, 99, 101)], {0: LIMIT}, sym=f"S{i}")[0] for i in range(5)]
    r = simulate(many, many[0]["days"], 1_000_000, FLAT)
    assert (len(r.trades), r.blocked) == (3, 2)


def test_charges_match_zerodha_rates():
    assert buy_charges(100_000).total == pytest.approx(100 + 3.07 + 0.1 + 0.18 * 3.17 + 15)
    assert sell_charges(100_000).total == pytest.approx(100 + 3.07 + 0.1 + 0.18 * 3.17 + 15.34)
    assert sell_charges(100_000, first_sale_today=False).dp == 0


# ---------- the report ----------

def bundle(n: int = 520, sigs: bool = True) -> dict:
    days = [d.isoformat() for d in weekdays(n)]
    bars = [IDLE] * n
    k = n - 100
    if sigs:
        bars[k + 1], bars[k + 2], bars[k + 3] = (102, 103, 99, 101), (103, 111, 102, 110), (112, 121, 111, 119)
    s, _ = stock(bars, {k: LIMIT} if sigs else {})
    s["rules"]["now"] = {"signals": s.pop("signals"), "setups": {days[k]: [5, ""], days[k + 9]: [0, "flat"]}}
    return {"version": "v", "as_of": days[-1], "indices": {"nifty50": ["I1"]}, "stocks": {"I1": s}, "stocks_ready": 1, "stocks_total": 1,
            "nifty": {d: 100 + i * 0.1 for i, d in enumerate(days)}}


def test_report_numbers():
    r = run_test(bundle(540), 12, "nifty50", 100_000, FLAT, "now")
    assert r.warnings == [] and r.start > "2025-12-23" and r.end == "2026-12-23"
    assert (r.trades, r.wins, r.win_rate_pct, r.calls) == (1, 1, 100.0, 1)
    assert r.net_profit == pytest.approx(3000 - r.charges_total, abs=0.02) and r.gross_profit == pytest.approx(3000, abs=0.02)
    assert r.end_value == pytest.approx(100_000 + r.net_profit) and r.rows[0].net == pytest.approx(r.net_profit, abs=0.02)
    assert sum(m.pnl for m in r.months) == pytest.approx(r.net_profit, abs=0.05)
    assert r.cagr_pct == pytest.approx(r.return_pct, abs=0.1) and r.max_drawdown_pct <= 0 and r.nifty_return_pct > 0
    assert r.xirr_pct is None  # a few good days alone are no yearly return
    now = next(x for x in r.compare if x.key == "now")
    assert (now.label, now.trades, now.net_profit, now.xirr_pct) == ("Old 7-step rules", 1, r.net_profit, r.xirr_pct)
    assert (1 + now.first_half_pct / 100) * (1 + now.second_half_pct / 100) == pytest.approx(1 + now.return_pct / 100, abs=2e-4)


def test_a_bundle_from_before_the_rule_sets_still_opens():
    b = bundle(540)
    s = b["stocks"]["I1"]
    s.update(s.pop("rules")["now"])
    r = run_test(b, 12, "nifty50", 100_000, FLAT, "now")
    assert r.trades == 1 and [x.key for x in r.lines][:1] == ["now"]
    with pytest.raises(ValueError):
        run_test(b, 12, "nifty50", 100_000, FLAT, "breakout")


# ---------- the rallies ----------

def test_rallies_need_the_rise_before_the_fall():
    flat = [(100, 101, 99, 100)] * 3
    up = [(p, p + 1, p - 1, p) for p in range(101, 131, 2)]
    find = lambda bars: rallies.find([b[1] for b in bars], [b[2] for b in bars])
    one = find(flat + up + [(115, 116, 110, 112)] + flat)
    assert [(r.low, r.high, r.running) for r in one] == [(99, 130, False)]
    assert find(flat + up)[0].running
    assert find(flat + up[:8] + [(100, 101, 98, 99)] + flat) == []  # under 20%, then a fall
    assert find(flat) == [] and find([]) == []


def test_a_buy_in_a_rally():
    bars = [(100, 101, 99, 100)] * 8 + [(p, p + 1, p - 1, p) for p in range(101, 131, 2)] + [(112, 113, 108, 110)]
    s, days = stock(bars, {})
    r = rallies.find(s["h"], s["l"])[0]
    i = r.lo + 8
    assert rallies.filled(s, {days[i]: ["buy", 110.0, 100.0, 120.0, 150.0, "x"]}, r) == (i + 1, s["o"][i + 1])
    assert rallies.filled(s, {days[i]: ["limit", 101.0, 95.0, None, 150.0, "x"]}, r) is None and rallies.filled(s, {}, r) is None


def test_index_closes_and_the_file_they_come_from():
    raw = "Index Name,Index Date,Open Index Value,High Index Value,Low Index Value,Closing Index Value\nNifty 50,23-12-2026,1,2,1,\"25,526.00\"\nNIFTY200 MOMENTUM 30,23-12-2026,-,-,-,30100.5\nNifty X,23-12-2026,-,-,-,-\n"
    assert nse_eod.parse_index_closes(raw) == {"nifty50": 25526.0, nse_eod.index_key("Nifty200 Momentum 30"): 30100.5}
    asked: list[str] = []

    def fetch(d: date) -> dict[str, float]:
        asked.append(d.isoformat())
        if d.isoformat() == "2026-12-21":
            raise nse_eod.NotPublished("holiday")
        return {"nifty500": 200.0 + d.day}
    bs, notes, days = BundleStore(), {}, ["2026-12-21", "2026-12-22", "2026-12-23"]
    want = {"nifty500": {"2026-12-22": 222.0, "2026-12-23": 223.0}}
    assert job._indexes(bs, days, fetch, None, notes) == want and len(asked) == 3
    assert job._indexes(bs, days, fetch, None, notes) == want and len(asked) == 3 and "nifty500 2" in notes["indexes"]


def test_indexes_are_bought_and_held():
    b = bundle(540)
    days = sorted(b["nifty"])
    b["indexes"] = {"nifty500": {d: 100.0 * (1.2 if d >= "2026-08-03" else 1.0) for d in days}, "midcap150": {d: 1.0 for d in days[-5:]}}
    r = run_test(b, 12, "nifty50", 100_000, FLAT, "now")
    assert [x.key for x in r.indexes] == ["nifty50", "nifty500"]  # the other two have no close before the first day
    fifty, wide = r.indexes
    assert fifty.return_pct == r.nifty_return_pct and (wide.return_pct, wide.first_half_pct, wide.second_half_pct) == (20.0, 0.0, 20.0)
    assert all(len(x.values) == len(r.curve) for x in r.lines) and next(x for x in r.lines if x.key == "nifty500").values[-1] == 120_000
    assert next(x for x in r.lines if x.key == "now").values[-1] == round(r.end_value)


def test_large_companies_inside_a_wider_index():
    stocks, nifty = market_of()
    b = {"stocks": stocks, "indices": {"nifty50": list(stocks)[:10], "nifty100": list(stocks)[:20], "nifty500": list(stocks)}, "nifty": nifty, "market": strong.enrich(stocks, nifty)}
    rows, days, _ = report.period(b, 6, "nifty500")
    out, names = lab.Lab(), [s["symbol"] for s in stocks.values()]
    lab._large(out, rows, days, RiskParams(), b["market"], nifty, set(names[:10]), set(names[:20]))
    live = run_test(b, 6, "nifty500", lab.AMOUNT)
    bought = [int(x.split("bought ")[1].split(",")[0]) for x in out.large if " stocks, average" in x]
    assert len(bought) == 6 and sum(bought) == live.trades
    assert next(x for x in out.large if x.startswith("live: ")).startswith(f"live: {live.return_pct:+.1f}%")


def test_levers_by_the_state_of_the_market():
    stocks, nifty = market_of()
    b = {"stocks": stocks, "indices": {"nifty500": list(stocks)}, "nifty": nifty, "market": strong.enrich(stocks, nifty, {k: f"S{i % 4}" for i, k in enumerate(stocks)})}
    rows, days, _ = report.period(b, 6, "nifty500")
    rule = BY_KEY[settings.live_rule]
    live = run_test(b, 6, "nifty500", lab.AMOUNT)
    got = {r.key: r for r in regimes.levers(rows, days, lab.AMOUNT, RiskParams(), b["market"], rule, 2)}
    assert list(got) == list(regimes.LEVERS)
    assert (got["live"].return_pct, got["live"].trades) == (live.return_pct, live.trades) and live.trades > 0

    kind = {d: regimes.KINDS[i // 5 % 3] for i, d in enumerate(sorted(b["market"]))}
    views, top = report.views_of(rows, rule, days[0], b["market"]), regimes.best_of_sector(rows)
    calls = lambda key: {(v["symbol"], d): x for v in regimes.lever(key, views, kind, top)[0] for d, x in v["signals"].items()}
    every = calls("live")
    assert calls("cash") == {k: x for k, x in every.items() if kind[k[1]] == "strong"}
    assert calls("best") == {k: x for k, x in every.items() if k[0] in top[k[1]]}
    assert all(sum(s["symbol"] in v for s in rows[i::4]) <= regimes.BEST_OF_SECTOR for v in top.values() for i in range(4))
    for k, x in calls("wide").items():  # further away, only when the market isn't strong
        assert x[1] - x[2] == pytest.approx((every[k][1] - every[k][2]) * (1 if kind[k[1]] == "strong" else 1.5), abs=0.011)
    assert not any(kind[d] == "weak" for _, d in calls("full"))

    left, risk, size, out = regimes.lever("out", views, kind, top)
    r = simulate(left, days, lab.AMOUNT, RiskParams(), rule.min_rr, rule.exit, scale=(risk, size, out))
    assert r.trades and any(t.why == "cash" for t in r.trades)
    for k in regimes.followed(rows, days, b["market"], nifty):
        assert k.calls == 0 or 0 <= k.wide_stopped_pct <= k.stopped_pct <= 100
    halves = regimes.followed(rows, days, b["market"], nifty)
    assert sum(k.evenings for k in halves) == len(days)


def test_gauges_never_use_later_prices():
    stocks, nifty = market_of()
    r, value = random.Random(4), 20_000.0
    for i, d in enumerate(sorted(nifty)):  # calm and jumpy spells of 40 sessions
        value *= 1 + r.gauss(0.001, 0.004 if i // 40 % 2 else 0.012)
        nifty[d] = value
    b = {"stocks": stocks, "indices": {"nifty500": list(stocks)}, "nifty": nifty, "market": strong.enrich(stocks, nifty)}
    rows, days, _ = report.period(b, 6, "nifty500")
    full = regimes.gauges(rows, days, b["market"], nifty)
    assert set(full["quiet"].values()) == {True, False} and len(full["working"]) > 60
    cut = days[len(days) // 2]
    early = {k: {**s, **{x: s[x][:sum(d <= cut for d in s["days"])] for x in ("days", "o", "h", "l", "c")}} for k, s in stocks.items()}
    past = regimes.gauges(report.period({**b, "stocks": early}, 6, "nifty500")[0], days, b["market"], {d: x for d, x in nifty.items() if d <= cut})
    for g in regimes.GAUGES:
        assert past[g] and all(past[g][d] == full[g][d] for d in past[g] if d <= cut)

    got = {r.key: r for r in regimes.gauged(rows, days, lab.AMOUNT, RiskParams(), b["market"], nifty, 0)}
    live = run_test(b, 6, "nifty500", lab.AMOUNT, rules=regimes.GAUGED[0])
    assert (got[live.rules].return_pct, got[live.rules].trades) == (round(live.return_pct, 1), live.trades) and len(got) == 2 * (1 + 2 * len(regimes.PLANS))
    seen = regimes.gauge_rows(rows, days, b["market"], nifty)
    assert sum(r.calls for r in seen if r.gauge == "stock") == sum(k.calls for k in regimes.followed(rows, days, b["market"], nifty)) > 0


def test_indicators_of_a_call():
    s, nifty = market_of(1, 330)
    s = s["I0"]
    d = s["days"][300]
    call = {d: ["buy", 100.0, 92.0, 0, 0, "s", 0.5]}
    row = avoid.indicators(s, call, nifty)[d]
    assert set(row) == set(avoid.LABELS) and row["stop"] == pytest.approx(8.0) and None not in row.values()
    c = s["c"][281:301]
    sd = (sum((x - sum(c) / 20) ** 2 for x in c) / 20) ** 0.5
    assert row["boll"] == pytest.approx((c[-1] - (sum(c) / 20 - 2 * sd)) / (4 * sd))
    assert row["wma20"] == pytest.approx((c[-1] / (sum((i + 1) * x for i, x in enumerate(c)) / 210) - 1) * 100)
    assert 0 <= row["stoch"] <= 100 and 0 <= row["adx"] <= 100 and 0 <= row["rsi_week"] <= 100
    cut = {**s, **{k: s[k][:301] for k in ("days", *"ohlcv")}}  # nothing after that evening is used
    assert avoid.indicators(cut, call, {k: x for k, x in nifty.items() if k <= d})[d] == row
    up = [float(100 + i) for i in range(60)]
    assert avoid.adx([x + 1 for x in up], [x - 1 for x in up], up)[-1] == pytest.approx(100)
    assert avoid.adx([11.0] * 60, [9.0] * 60, [10.0] * 60)[-1] == 0


def test_filters_against_losing_trades():
    stocks, nifty = market_of(60)
    b = {"stocks": stocks, "indices": {"nifty500": list(stocks)}, "nifty": nifty, "market": strong.enrich(stocks, nifty)}
    rows, days, _ = report.period(b, 6, "nifty500")
    r = avoid.losses(rows, days, lab.AMOUNT, RiskParams(), b["market"], nifty, BY_KEY[settings.live_rule], 2)
    live = run_test(b, 6, "nifty500", lab.AMOUNT)
    assert r.calls >= 60 and (r.live.return_pct, r.live.trades, r.live.skipped) == (round(live.return_pct, 1), live.trades, 0)
    assert len(r.usual) == len(avoid.USUAL) and r.learned and all(f.losers + f.winners == f.skipped for f in [*r.learned, *r.usual])
    # another order buys the same calls, so the first row is the live setup itself
    assert [o.label for o in r.orders] == ["Live order", *avoid.FIRST] and (r.orders[0].return_pct, r.orders[0].trades) == (r.live.return_pct, r.live.trades)
    assert all(0 <= x <= 100 for o in r.orders for x in o.beats_pct)
    # a new listing has no weekly RSI yet: its call comes last
    views = report.views_of(rows, BY_KEY[settings.live_rule], days[0], b["market"])
    none = {(v["symbol"], d): dict.fromkeys(avoid.LABELS) for v in views for d in v["signals"]}
    assert len(avoid.orders(views, days, lab.AMOUNT, RiskParams(), BY_KEY[settings.live_rule], none, 1)) == 5
    assert avoid._worst_third([(float(i), 1.0 if i < 40 else -1.0) for i in range(60)]) == (39.0, True)
    assert avoid._worst_third([(float(i), -1.0 if i < 20 else 1.0) for i in range(60)]) == (20.0, False)


def test_a_volume_profile():
    # a wide day with little volume, then most of it between 100 and 110
    p = volume_test.Profile([150.0, 110.0, 110.0], [50.0, 100.0, 100.0], [100.0, 900.0, 900.0], 0, 2)
    assert 100 <= p.val <= p.poc <= p.vah <= 111 and p.core == pytest.approx((100, 111)) and sum(p.at) == pytest.approx(1900)
    assert p.share(100, 110) > volume_test.THICK and p.share(120, 140) < volume_test.THIN and p.share(151, 160) == 0
    assert p.next_thick(60) == pytest.approx(100) and p.next_thick(40) == pytest.approx(100) and p.next_thick(105) is None and p.next_thick(200) is None


def test_volume_profile_calls_never_use_later_prices():
    stocks, nifty = market_of(40, 500)
    strong.enrich(stocks, nifty)
    seen = {k: 0 for k in volume_test.SETUPS}
    for s in stocks.values():
        whole = volume_test.Reader(s)
        every = whole.signals()
        for keep in (330, 407):
            cut = volume_test.Reader({**s, **{x: s[x][:keep] for x in ("days", *"ohlcv", "signs")}})
            last = s["days"][keep - 1]
            assert cut.signals() == {k: {d: x for d, x in calls.items() if d <= last} for k, calls in every.items()}
            sig = ["buy", s["c"][keep - 1], s["c"][keep - 1] * 0.92]
            assert cut.passes(keep - 1, sig) == whole.passes(keep - 1, sig) and set(whole.passes(keep - 1, sig)) == set(volume_test.FILTERS)
            assert cut.naked(keep - 1, s["c"][keep - 1]) == whole.naked(keep - 1, s["c"][keep - 1])
        for k, calls in every.items():
            seen[k] += len(calls)
            for _, price, stop, t1, final, _ in calls.values():
                assert stop < price < (t1 or final) <= final and price - stop <= price * volume_test.MAX_RISK + 0.01
    assert all(seen.values())


def test_a_volume_profile_call_alone_ends_as_in_the_replay():
    stocks, nifty = market_of(30, 500)
    strong.enrich(stocks, nifty)
    done = 0
    for s in stocks.values():
        for d, sig in volume_test.Reader(s).signals()["back"].items():
            i = s["days"].index(d)
            days = s["days"][i:]
            r = simulate([{**s, "events": {}, "signals": {d: sig}}], days, 100_000_000, FLAT, volume_test.MIN_REWARD, "today", report.SLIPPAGE_PCT)
            got = volume_test.outcome(s, i, sig)
            assert bool(r.trades) == (got is not None)
            for t in r.trades:  # charges are a little different for a large amount
                assert got == pytest.approx(t.gross(r.marks.get(t.symbol, 0.0)) / t.risk, abs=volume_test.COST * t.entry / (t.entry - t.stop0) + 0.01)
                done += 1
    assert done > 20


def test_volume_profile_next_to_the_live_setup():
    stocks, nifty = market_of(40, 400)
    b = {"stocks": stocks, "indices": {"nifty500": list(stocks)}, "nifty": nifty, "market": strong.enrich(stocks, nifty)}
    rows, days, _ = report.period(b, 6, "nifty500")
    live = run_test(b, 6, "nifty500", lab.AMOUNT)
    x = volume_test.run(rows, days, lab.AMOUNT, RiskParams(), b["market"], BY_KEY[settings.live_rule], 2)
    assert (x.joined[0].return_pct, x.joined[0].trades) == (round(live.return_pct, 1), live.trades) and live.trades
    assert len(x.alone) == 2 * len(volume_test.SETUPS) and len(x.money) == 4 * len(volume_test.SETUPS) and len(x.joined) == 2 + len(volume_test.OWN)
    assert [f.key for f in x.filters] == list(volume_test.FILTERS) and all(f.skip_pct is None or f.skipped for f in x.filters) and any(f.skipped for f in x.filters)
    assert all(f.return_pct == x.joined[0].return_pct for f in x.filters if not f.skipped)


def test_care_takes_profit_protects_it_and_limits_new_buys():
    # bought at 100 with the stop at 90; the high of 111 is 1.1R, then it falls back
    e, days = stock([(100, 101, 99, 100)] * 60 + [(100, 104, 99, 103), (103, 111, 102, 108), (108, 109, 95, 96), (96, 97, 88, 89)] + [(89, 90, 88, 89)] * 12, {59: ["buy", 100.0, 90.0, 120.0, 900.0, "s", 0.5]}, {}, "A")
    go = lambda care, stocks=[e]: simulate(stocks, days[55:], 100_000, RiskParams(), 0, "goal", care=care)
    plain = go(None).trades[0]
    assert [x["reason"] for x in plain.exits] == ["stop"] and go(Care()).trades[0].exits == plain.exits
    half, whole, even = (go(Care(**k)).trades[0].exits for k in ({"book_r": 1}, {"book_r": 1, "book_part": 1}, {"even_r": 1}))
    assert [(x["reason"], x["price"]) for x in half] == [("booked", 110.0), ("breakeven", 100.0)] and half[0]["shares"] == plain.shares // 2
    assert [(x["reason"], x["price"]) for x in whole] == [("booked", 110.0)] and [(x["reason"], x["price"]) for x in even] == [("breakeven", 100.0)]
    flat, _ = stock([(100, 101, 99, 100)] * 60 + [(100, 101, 95, 97)] * 16, {59: ["buy", 100.0, 90.0, 120.0, 900.0, "s", 0.5]}, {}, "A")
    assert [x["reason"] for x in go(Care(slow=3), [flat]).trades[0].exits] == ["slow"] and not go(None, [flat]).trades[0].exits
    many = [stock([(100, 101, 99, 100)] * 60 + [(100, 101, 95, 97)] * 2 + [(97, 98, 85, 86)] * 14, {59 + i: ["buy", 100.0, 90.0, 120.0, 900.0, "s", 0.5]}, {}, name)[0] for i, name in enumerate("ABC")]
    most = lambda care: len(go(care, many).trades)
    assert most(None) >= 2 and most(Care(week_buys=1)) == most(Care(unproven=1)) == most(Care(most_open=1)) == 1


def test_calmer_ways_next_to_the_live_setup():
    stocks, nifty = market_of()
    b = {"stocks": stocks, "indices": {"nifty500": list(stocks)}, "nifty": nifty, "market": strong.enrich(stocks, nifty)}
    rows, days, _ = report.period(b, 6, "nifty500")
    x = calm.run(rows, days, lab.AMOUNT, RiskParams(), b["market"], nifty, BY_KEY[settings.live_rule], 2)
    live = run_test(b, 6, "nifty500", lab.AMOUNT)
    assert [w.way for w in x.ways] == list(calm.WAYS) and x.ways[0].return_pct == round(live.return_pct, 1) and x.ways[0].better_pct == x.ways[0].calmer_pct == 0
    assert len(x.months) == len(x.live) == len(x.nifty) and x.ways[0].worst_month_pct == min(x.live) == min(m.change_pct for m in x.bad)
    grown = 1.0
    for m in x.live:
        grown *= 1 + m / 100
    assert (grown - 1) * 100 == pytest.approx(live.return_pct, abs=0.5)


def test_the_rule_from_many_start_dates(monkeypatch):
    monkeypatch.setattr(regimes, "YEAR", 60)
    stocks, nifty = market_of()
    b = {"stocks": stocks, "indices": {"nifty500": list(stocks)}, "nifty": nifty, "market": strong.enrich(stocks, nifty)}
    rows, days, _ = report.period(b, 6, "nifty500")
    rule = BY_KEY[settings.live_rule]
    got = {r.way: r for r in regimes.proof(rows, days, lab.AMOUNT, RiskParams(), b["market"], nifty, rule, 1)}
    starts = len(range(0, len(days) - 60 + 1, regimes.START_EVERY))
    assert list(got) == list(regimes.WAYS) and all(r.runs == starts * 2 and len(r.by_start) == starts for r in got.values())
    assert got["live"].gain_pct == got["live"].better_pct == 0 and got["always 2x"].middle_pct != got["live"].middle_pct
    monkeypatch.setattr(regimes, "START_EVERY", 1000)  # one start: the live setup is the plain replay of those days
    one = regimes.proof(rows, days, lab.AMOUNT, RiskParams(), b["market"], nifty, rule, 0)[0]
    plain = simulate(report.views_of(rows, rule, days[0], b["market"]), days[:60], lab.AMOUNT, RiskParams(), rule.min_rr, rule.exit, report.SLIPPAGE_PCT, rule.slots)
    assert one.middle_pct == round((plain.curve[-1][1] / lab.AMOUNT - 1) * 100, 1)


def test_a_price_jump_while_owned_is_listed():
    e, days = stock([(100, 101, 99, 100)] * 70 + [(130, 131, 129, 130)] * 30, {60: ["buy", 100.0, 90.0, 120.0, 900.0, "s", 0.5]}, {}, "A")
    e["rules"], e["strong"], e["signs"] = {}, {"lead": e["signals"]}, [0] * 100
    e["against"] = [0] * 100
    market = {d: strong.BIT["nifty50"] for d in days}
    x = lab.Lab()
    lab._why(x, [e], days[50:], FLAT, market, {}, [])
    assert len(x.jumped) == 1 and x.jumped[0].startswith(f"A {days[70]} +30% +")


def test_xirr():
    assert report.xirr({"2025-01-01": -100.0, "2026-01-01": 112.0}) == pytest.approx(12.0, abs=0.01)
    assert report.xirr({"2025-01-01": -100.0, "2025-07-02": -100.0, "2026-01-01": 190.0}) == pytest.approx(-6.7, abs=0.1)
    assert report.xirr({"2025-01-01": -100.0}) is None and report.xirr({}) is None


def test_breakout_rule():
    cs = [Candle(ts=datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(days=i), open=100, high=101, low=98, close=100, volume=1000) for i in range(60)]
    last = Candle(ts=cs[-1].ts + timedelta(days=1), open=100, high=104, low=100, close=103.5, volume=1500)
    price, stop, t1, final = breakout([*cs, last])
    assert (price, stop) == (103.5, 97.9) and t1 == pytest.approx(103.5 + 2 * 5.6) and final > t1
    for bad in ({"volume": 1100}, {"close": 100.9}, {"high": 110}, {"close": 112.0, "high": 112.5}):
        assert breakout([*cs, last.model_copy(update=bad)]) is None


def test_rule_switches_only_act_when_on():
    """The live rules are the defaults; the looser sets find at least as many setups on the same candles."""
    assert RuleTweaks() == RuleTweaks(keep_setup=False, trend_only=False) and BY_KEY["now"].ote is None and BY_KEY["now"].tweaks is None
    sets = [*CALLED, RuleSet("keep", "", "", tweaks=RuleTweaks(keep_setup=True))]
    seen = {r.key: set() for r in sets}
    for seed in range(8):
        daily = walk(seed)
        for t in range(300, 520, 4):
            for k, (sig, _) in signals.read_day("X", daily, t, rules=sets)[0].items():
                if sig:
                    seen[k].add((seed, sig[5]))
    assert seen["now"] <= seen["keep"] and len(seen["trend"]) >= len(seen["now"]) and seen["breakout"]


def test_warns_without_a_year_of_candles_before_the_start():
    assert "needs candles from 23 Dec 2023" in run_test(bundle(540), 24, "nifty50", 100_000, rules="now").warnings[0]
    w = run_test(bundle(200, sigs=True), 12, "nifty50", 100_000, rules="now").warnings
    assert len(w) == 2 and "the test starts there" in w[1]
    assert run_test(bundle(540), 3, "nifty50", 100_000, rules="now").cagr_pct is not None


def test_no_calls_is_a_normal_result():
    r = run_test(bundle(540, sigs=False), 12, "nifty50", 100_000, rules="now")
    assert (r.trades, r.net_profit, r.charges_total, r.win_rate_pct) == (0, 0, 0, None)


def test_months_back_at_month_ends():
    assert months_back(date(2026, 5, 31), 3) == date(2026, 2, 28)
    assert months_back(date(2026, 12, 23), 12) == date(2025, 12, 23)


# ---------- the job and the API ----------

def test_job_continues_where_it_stopped_and_serves_the_tab(monkeypatch):
    monkeypatch.setattr(job, "FIRST_PASS_DAYS", 20)
    monkeypatch.setattr(signals, "KEEP_DAYS", 40)
    st, cs, bs = MemoryStore(), MemoryCandleStore(), BundleStore()
    for i in range(3):
        cs.save(f"I{i}", "1d", walk(i, 300))
    cs.save(NIFTY, "1d", walk(99, 300))
    fetch = lambda url: [{"symbol": f"S{i}", "isin": f"I{i}"} for i in range(3)]
    client = TestClient(app)
    app.dependency_overrides[get_bundle_store] = lambda: bs
    try:
        today = date(2026, 12, 23)
        r = job.run(st, cs, bs, today, deadline=time.monotonic() + job.SAVE_RESERVE_S - 1, fetch=fetch)  # already out of time
        assert r["partial"] and bs.load("ready") is None
        assert client.get("/api/backtest").json()["status"] == "preparing"
        r = job.run(st, cs, bs, today, fetch=fetch)
        assert not r["partial"] and r["stocks_ready"] == 3
        res = client.get("/api/backtest?months=3&universe=nifty50&amount=250000").json()
        assert [x["key"] for x in res["compare"]] == [settings.live_rule] and res["rules_label"] == "Live setup"
        assert client.get("/api/backtest?months=3&rules=breakout").json()["rules_label"] == "Buy breakouts"
        assert client.get("/api/backtest?rules=other").status_code == 422
        assert res["status"] == "ok" and res["amount"] == 250000 and res["stocks"] == 3 and res["warnings"]
        assert client.get("/api/backtest?amount=5").status_code == 422
        done = {i: list(e["done"]) for i, e in bs.load("ready")["stocks"].items()}
        cs.save("I0", "1d", [walk(0, 300)[-1].model_copy(update={"ts": datetime(2026, 12, 24, 3, 45, tzinfo=timezone.utc)})])
        job.run(st, cs, bs, date(2026, 12, 24), fetch=fetch)
        after = bs.load("ready")["stocks"]
        assert set(after["I0"]["done"]) - set(done["I0"]) == {"2026-12-24"} and after["I1"]["done"] == done["I1"]
    finally:
        app.dependency_overrides.pop(get_bundle_store)


def three_stocks() -> tuple[MemoryStore, MemoryCandleStore, dict]:
    st, cs = MemoryStore(), MemoryCandleStore()
    for i in range(3):
        cs.save(f"I{i}", "1d", walk(i, 300))
    cs.save(NIFTY, "1d", walk(99, 300))
    return st, cs, dict(today=date(2026, 12, 23), fetch=lambda url: [{"symbol": f"S{i}", "isin": f"I{i}"} for i in range(3)])


def test_shares_run_elsewhere_give_the_same_result(monkeypatch):
    monkeypatch.setattr(job, "FIRST_PASS_DAYS", 20)
    monkeypatch.setattr(signals, "KEEP_DAYS", 40)
    st, cs, kw = three_stocks()
    here, there = BundleStore(), BundleStore()
    job.run(st, cs, here, **kw)

    def invoke(event):  # as a Lambda does: JSON in, JSON out
        return json.loads(json.dumps(job.run_part(json.loads(json.dumps(event)), cs, there)))

    r = job.run(st, cs, there, invoke=invoke, parallel=3, **kw)
    assert not r["partial"] and r["stocks_ready"] == 3 and there.load("ready") == here.load("ready")

    def broken(event):
        raise RuntimeError("out of memory")

    r = job.run(st, cs, there, invoke=broken, parallel=3, **kw)
    assert r["partial"] and r["notes"] and there.load("ready") == here.load("ready")  # the previous result stays


def test_only_a_new_or_changed_rule_set_is_worked_out_again(monkeypatch):
    monkeypatch.setattr(job, "FIRST_PASS_DAYS", 20)
    monkeypatch.setattr(signals, "KEEP_DAYS", 40)
    st, cs, kw = three_stocks()
    bs = BundleStore()
    job.run(st, cs, bs, **kw)
    want = bs.load("ready")["stocks"]
    names = {f"part-{job.part_of(i):02d}" for i in want}
    for n in names:
        b = bs.load(n, fresh=True)
        for e in b["stocks"].values():
            del e["rules"]["trend"]
            e["rules"]["breakout"] = {"version": "old", "signals": {"x": 1}, "setups": {}}
        bs.save(n, b)
    asked = []
    read = signals.read_day
    monkeypatch.setattr(signals, "read_day", lambda *a: asked.append([r.key for r in a[5]]) or read(*a))
    r = job.run(st, cs, bs, **kw)
    assert not r["partial"] and bs.load("ready")["stocks"] == want
    assert asked and all(k == ["trend", "breakout"] for k in asked)
    asked.clear()
    job.run(st, cs, bs, **kw)
    assert not asked


def test_a_rule_set_still_loading_is_left_out():
    entry = signals.blank("X")
    entry["rules"]["trend"]["before"] = "2026-06-01"
    assert signals.view(entry, "trend", "2026-01-01") is None and signals.view(entry, "trend", "2026-06-01") is not None
    assert signals.view({**entry, "rules": {}}, "now") is None


# ---- the strong stock buys, the ways to sell and the combinations (strong.py, lab.py) ----

def market_of(n: int = 40, bars: int = 300) -> tuple[dict, dict[str, float]]:
    """Made-up stocks with bars only, as the shares hand them over."""
    rnd, days, stocks = random.Random(7), [d.isoformat() for d in weekdays(bars)], {}
    for k in range(n):
        p, drift, e = 500.0, rnd.gauss(0.0005, 0.003), signals.blank(f"S{k}")
        for d in days:
            o, p = p, p * (1 + drift + rnd.gauss(0, 0.02))
            for x, y in zip("ohlcv", (o, max(o, p) * 1.005, min(o, p) * 0.995, p, rnd.lognormvariate(12, 0.5))):
                e[x].append(round(y, 2))
        e.update(first=days[0], days=days, done=days)
        stocks[f"I{k}"] = e
    return stocks, {d: 20_000 + 10.0 * i for i, d in enumerate(days)}


def test_strong_signs_and_buys_never_use_later_prices():
    full, nifty = market_of(bars=330)
    cut, _ = market_of(bars=330)
    keep = 305
    for e in cut.values():
        for x in ("days", "o", "h", "l", "c", "v", "done"):
            e[x] = e[x][:keep]
    last = cut["I0"]["days"][-1]
    all_market = strong.enrich(full, nifty)
    cut_market = strong.enrich(cut, {d: v for d, v in nifty.items() if d <= last})
    assert cut_market == {d: v for d, v in all_market.items() if d <= last}
    bought = 0
    for k, e in cut.items():
        assert e["signs"] == full[k]["signs"][:keep] and e["score"] == {d: n for d, n in full[k]["score"].items() if d <= last}
        for name, buys in e["strong"].items():
            assert buys == {d: s for d, s in full[k]["strong"][name].items() if d <= last}
            bought += len(buys)
            for d, (action, price, stop, t1, final, *_) in buys.items():
                assert action == "buy" and stop < price < (t1 or final) <= final and price == e["c"][e["days"].index(d)]
    ranked = [strong.ranking(list(x.values()), m, True) for x, m in ((cut, cut_market), (full, all_market))]
    assert all(a["signals"] == {d: s for d, s in b["signals"].items() if d <= last} for a, b in zip(*ranked)) and any(a["signals"] for a in ranked[0])
    assert bought and all(set(e["strong"]["lead"]) <= set(e["strong"]["wide"]) for e in cut.values())
    thin = full["I0"]
    thin["thin"] = thin["days"]
    strong.enrich(full, nifty)
    assert not any(thin["strong"].values()) and not any(x & strong.KNOWN for x in thin["signs"])


def test_early_buys_come_no_later_than_the_20_day_high():
    # flat, a fall over 25 days, then a steady rise with one strong day on high volume
    path = [100.0] * 60 + [100 - i for i in range(1, 26)] + [75 + 1.2 * i for i in range(1, 26)]
    s, days = stock([(p, p * 1.002, p * 0.998, p) for p in path], {})
    s["v"] = [1e6] * len(days)
    s["v"][88], s["l"][88] = 3e6, s["c"][87]
    for x in ("c", "h"):
        s[x][88] = s["c"][87] * 1.05
    strong.enrich({"I": s}, {d: 100.0 for d in days})
    first = {e: min((days.index(d) for d in s["strong"][e] if days.index(d) > 84), default=999) for e in ("wide", *strong.EARLY)}
    assert first["surge"] == 88 and first["high10"] < first["wide"] and first["back20"] < first["wide"] < 999
    x = run_test({"stocks": {"I": s}, "indices": {"nifty50": ["I"]}, "nifty": {}, "market": {}}, 3, "nifty50", 100_000, rules="surge.avg50.all")
    assert x.trades == 1


def quiet_stock() -> tuple[dict, list[str]]:
    s, days = stock([(p, p * 1.01, p * 0.99, p) for p in (100 + (i % 2) for i in range(160))], {})
    s["v"] = [1e6] * 160
    return s, days


def test_signs_of_large_buyers():
    s, days = quiet_stock()
    fell = {d: 100.0 - i * 0.1 for i, d in enumerate(days)}
    usual = {d: [40.0, 20_000.0] for d in days}
    has = lambda bits: {k for k, b in footprints.BIT.items() if bits & b}
    assert footprints.read(s, fell, {})[-1] & footprints.QUIET
    assert not has(footprints.read(s, fell, {})[-1]) & {"deliv", "bigday", "size"}  # no delivery file, no such sign
    assert not has(footprints.read(s, fell, usual)[-1]) & {"deliv", "bigday", "size", "dry"}
    more = {**usual, **{d: [55.0, 30_000.0] for d in days[-10:]}}
    assert {"deliv", "size", "holds"} <= has(footprints.read(s, fell, more)[-1])
    s["v"][-3] = 4e6
    assert "bigday" in has(footprints.read(s, fell, usual)[-1])
    s["v"][-10:] = [5e5] * 10
    assert "dry" in has(footprints.read(s, fell, usual)[-1])
    whole = footprints.read(s, fell, more)
    cut = {k: v[:120] if isinstance(v, list) else v for k, v in s.items()}
    assert footprints.read(cut, fell, more) == whole[:120]  # later days never change an evening
    s["c"][-1] = 115.0
    assert footprints.read(s, fell, more)[-1] == 0  # no longer quiet


def test_heavy_delivery_while_the_nifty_falls_is_bought_once():
    s, days = quiet_stock()
    s["h"], s["l"] = [x + 2 for x in s["c"]], [x - 2 for x in s["c"]]
    s["v"][150] = 4e6
    strong.enrich({"I": s}, {d: 100.0 - i * 0.1 for i, d in enumerate(days)}, daily={"X": {d: [40.0, 20_000.0] for d in days}})
    assert list(s["strong"]["held"]) == [days[150]]
    strong.enrich({"I": s}, {d: 100.0 + i * 0.1 for i, d in enumerate(days)}, daily={"X": {d: [40.0, 20_000.0] for d in days}})
    assert not s["strong"]["held"]  # the Nifty rose


def test_delivery_file_is_read():
    text = ("SYMBOL, SERIES, DATE1, PREV_CLOSE, TURNOVER_LACS, NO_OF_TRADES, DELIV_QTY, DELIV_PER\n"
            "AAA, EQ, 23-Dec-2026, 10, 50.00, 200, 500, 45.10\nAAA, BE, 23-Dec-2026, 10, 50, 200, 500, 100\nBBB, EQ, 23-Dec-2026, 10, 50, 200, -, -\n")
    assert nse_eod.parse_delivery(text) == {"AAA": [45.1, 25_000]}


def test_delivery_days_are_read_once_and_a_refusal_stops():
    bs, asked, days = BundleStore(), [], ["2026-12-21", "2026-12-22", "2026-12-23"]

    def fetch(d):
        asked.append(d.isoformat())
        if d.day == 23:
            raise nse_eod.NotPublished("later")
        return {"S": [40.0, 1.0], "OTHER": [1.0, 1.0]}

    rows, waiting = job._delivery(bs, days, {"S"}, fetch, None, {})
    assert rows == {"S": {d: [40.0, 1.0] for d in days[:2]}} and not waiting
    asked.clear()
    job._delivery(bs, days, {"S"}, fetch, None, {})
    assert asked == days[2:]  # only the file that was not out yet

    def refuse(d):
        asked.append(d)
        raise nse_eod.NseError("403")

    asked.clear()
    notes: dict = {}
    rows, waiting = job._delivery(BundleStore(), [f"2026-11-{i:02d}" for i in range(1, 31)], {"S"}, refuse, None, notes)
    assert rows == {} and not waiting and len(asked) < 20 and "403" in notes["delivery"]


def test_ahead_takes_the_first_of_the_two():
    c = [100.0] * 4
    assert strong.ahead([100, 110, 121, 100], [100, 95, 95, 80], c, 0) is True
    assert strong.ahead([100, 110, 121, 100], [100, 89, 95, 80], c, 0) is False
    assert strong.ahead([100, 121, 100, 100], [100, 89, 95, 95], c, 0) is False  # both in one candle: the fall counts
    assert strong.ahead([100, 110, 110, 100], [100, 95, 95, 95], c, 0) is None


def test_other_ways_to_sell():
    up = [(100 + 2 * i, 103 + 2 * i, 99 + 2 * i, 102 + 2 * i) for i in range(30)]  # 100 to 160
    down = [(160 - 6 * i, 161 - 6 * i, 153 - 6 * i, 154 - 6 * i) for i in range(8)]
    e, days = stock([(100, 101, 99, 100)] * 60 + up + down, {60: ["buy", 102.0, 92.0, 122.0, 202.0, "s"]}, {70: ["choch"]})
    lags = strong.LAGS_NIFTY | strong.LAGS_SECTOR
    e["against"] = [lags] * len(days)
    e["weeks"] = {}
    got = {x: simulate([e], days[60:], 100_000, FLAT, exit=x).trades[0] for x in EXITS}
    assert got["today"].reason == "choch" and got["today"].closed == days[71]  # the others don't look at the trend turning
    t = got["three"]
    assert (t.reason, len(t.exits)) == ("target", 1) and t.exits[0]["price"] == pytest.approx(t.entry + 3 * (t.entry - 92))
    assert got["avg20"].reason == "average" and got["avg20"].closed > days[90] and got["avg20"].t1_hit is False
    assert got["avg50"].closed > got["avg20"].closed
    assert got["atr3"].reason == "trail" and got["atr3"].closed > days[90] and got["atr3"].exits[0]["price"] > 130


def test_a_fall_with_the_market_is_held_and_a_weak_stock_is_sold():
    up = [(100 + i, 102 + i, 99 + i, 101 + i) for i in range(40)]
    down = [(141 - 3 * i, 142 - 3 * i, 137 - 3 * i, 138 - 3 * i) for i in range(8)]
    back = [(119 + i, 121 + i, 118 + i, 120 + i) for i in range(30)]
    lags = strong.LAGS_NIFTY | strong.LAGS_SECTOR
    e, days = stock([(100, 101, 99, 100)] * 60 + up + down + back, {60: ["buy", 101.0, 91.0, None, 1000.0, "s"]})
    run = lambda x, against: simulate([{**e, "against": [against] * len(days)}], days[60:], 100_000, FLAT, exit=x).trades[0]
    sold = run("avg50", 0)
    assert sold.reason == "average"
    assert run("weak50", strong.LAGS_NIFTY).closed is None  # its sector fell as much
    assert run("weak50", lags).closed == sold.closed
    assert run("alone50", lags | strong.NIFTY_DOWN).closed is None and run("alone50", 0).closed == sold.closed
    assert run("weak50", 0).stop == sold.stop  # the stop stays
    n, back_up, fell, stayed = stay.after_sales([sold], {"X": e})
    assert (n, back_up, fell) == (1, 1, 0) and stayed > 0


def test_weekly_closes_under_the_40_week_average():
    s, days = stock([(p, p + 1, p - 1, p) for p in [100.0] * 220 + [90.0] * 20], {})
    got = strong.weeks_under(days, s["c"])
    assert all(date.fromisoformat(d).weekday() == 4 for d in got) and len(got) <= len(days) // 5 - 38
    assert [got[d] for d in sorted(got) if d <= days[219]][:-1] and not any(v for d, v in got.items() if d <= days[219])
    assert all(v for d, v in got.items() if d > days[219])
    assert strong.weeks_under(days[:-2], s["c"][:-2]).items() <= got.items()  # later days never change a finished week


def early_warning(after: list[float]) -> tuple[dict, list[str], int]:
    """A steady rise, a buy, a dip under the 50-day average, then `after`."""
    path = [50 + 0.2 * i for i in range(250)] + [99 - 0.6 * i for i in range(20)] + after
    s, days = stock([(p, p * 1.002, p * 0.998, p) for p in path], {249: ["buy", 99.8, 40.0, None, 9999.0, "s"]})
    s["weeks"], s["against"] = strong.weeks_under(days, s["c"]), [0] * len(days)
    return s, days, 250


def test_selling_half_early_and_waiting_for_the_40_week_break():
    s, days, i = early_warning([87 - 0.8 * i for i in range(50)])  # the dip was the start of a fall
    got = stay._hold(s, i, strong.average(s["c"], 50))
    assert got["avg50"][0] > got["half50"][0] > got["week40"][0] > -30 and got["avg50"][1] < got["week40"][1] and not got["week40"][2]
    assert got["weak50"] == got["week40"]  # never weaker than the market here: it waits
    run = lambda x: simulate([s], days[249:], 100_000, FLAT, exit=x).trades[0]
    all_out, half, wait = run("avg50"), run("half50"), run("week40")
    assert all_out.closed < wait.closed == half.closed
    assert [x["reason"] for x in half.exits] == ["half", "average"] and half.exits[0]["date"] == all_out.closed
    assert half.exits[0]["shares"] == half.shares // 2 and all_out.gross(0) > half.gross(0) > wait.gross(0)

    s, days, i = early_warning([87 + 1.0 * i for i in range(50)])  # the dip was only a dip
    got = stay._hold(s, i, strong.average(s["c"], 50))
    assert got["week40"][0] > got["half50"][0] > got["avg50"][0] and got["week40"][2]


def test_a_stock_against_the_market_and_its_sector():
    stocks, nifty = market_of(n=8, bars=120)
    strong.enrich(stocks, nifty, {k: "IT" for k in list(stocks)[:4]})
    d = 100
    c = {k: s["c"][d] / s["c"][d - 20] for k, s in stocks.items()}
    days = stocks["I0"]["days"]
    market = nifty[days[d]] / nifty[days[d - 20]]
    for k, s in stocks.items():
        assert bool(s["against"][d] & strong.LAGS_NIFTY) == (c[k] < market) and not s["against"][d] & strong.NIFTY_DOWN
    it = [bool(stocks[f"I{i}"]["against"][d] & strong.LAGS_SECTOR) for i in range(4)]
    assert 0 < sum(it) < 4  # some do worse than their own sector and some better
    assert all(bool(stocks[f"I{i}"]["against"][d] & strong.LAGS_SECTOR) == (c[f"I{i}"] < market) for i in range(4, 8))  # no sector: the Nifty


def test_the_largest_fall_is_shown_next_to_the_nifty():
    curve = [("a", 110.0), ("b", 99.0), ("c", 88.0), ("d", 120.0), ("e", 110.0)]
    f = report.largest_fall(100, curve, {"a": 200.0, "bb": 150.0})  # no Nifty close on c
    assert (f.pct, f.start, f.end, f.nifty_pct) == (-20.0, "a", "c", -25.0)
    assert report.largest_fall(100, [("a", 101.0)], {}) is None


def rule_return(b: dict, key: str) -> float:
    return run_test(b, 6, "nifty50", lab.AMOUNT, rules=key).return_pct


def test_combinations_and_signs():
    stocks, nifty = market_of()
    market = strong.enrich(stocks, nifty, {k: f"Sector {int(k[1:]) % 4}" for k in stocks})
    b = {"stocks": stocks, "indices": {"nifty50": list(stocks)}, "nifty": nifty, "market": market}
    x = lab.build(b, 6, "nifty50")
    assert x.tried == len(COMBOS) == len({r.key for r in COMBOS}) and {r.calls_from for r in COMBOS} == set(BUYS) and x.today.key == "now.today.all"
    assert len(x.signs) == len(strong.SIGNS) and x.rallies and sum(c.count for c in x.started) >= x.rallies
    weaker = [min(r.first_half_pct, r.second_half_pct) for r in x.combos]
    assert weaker == sorted(weaker, reverse=True) and all(r.rallies_traded <= x.rallies * 2 for r in x.combos)
    assert all(r.late_pct is None or 0 <= r.late_pct <= 100 for r in x.combos)
    # the row and the full result of the same combination agree
    top = x.combos[0]
    r = run_test(b, 6, "nifty50", lab.AMOUNT, rules=top.key)
    assert (r.trades, r.net_profit, r.xirr_pct) == (top.trades, top.net_profit, top.xirr_pct)
    # the tab opens on the live setup, first among the few it is compared with
    live = run_test(b, 6, "nifty50", lab.AMOUNT)
    assert live.rules == live.live == live.compare[0].key == settings.live_rule and live.rules_label == live.compare[0].label == "Live setup"
    assert len(live.compare) == 1 and live.net_profit == live.compare[0].net_profit  # never next to other setups
    assert {r.key for r in x.compared} == {settings.live_rule, *(k for k, _, _ in report.COMPARED)} - {"now"}
    why = {r.label: (r.first, r.second) for r in x.why}
    assert why["live setup %"] == pytest.approx((live.compare[0].first_half_pct, live.compare[0].second_half_pct), abs=0.06)
    assert sum(why["trades"]) == live.trades
    # a market filter only takes buys away
    days = [d for d, v in market.items() if v & strong.BIT["breadth"]]
    seen = report.views_of(list(stocks.values()), BY_KEY["wide.atr3.breadth"], "2000-01-01", market)
    assert {d for v in seen for d in v["signals"]} <= set(days)
    both = report.views_of(list(stocks.values()), BY_KEY["wide.atr3.checks"], "2000-01-01", market)
    need = sum(strong.BIT[k] for k in ("nifty50", "breadth", "sector"))
    kept = [(v, d) for v in both for d in v["signals"]]
    assert kept and all(v["signs"][v["days"].index(d)] & need == need for v, d in kept) and len(kept) < sum(len(v["signals"]) for v in seen)
    assert all(r.was_up_pct + r.rose_later_pct + r.fell_pct == pytest.approx(100, abs=1.5) for r in x.losses) and x.losses
    assert {r.key.split(".")[0] for r in x.checks} == set(lab.CHECKED) and [m.key for m in x.money] == list(lab.WATCHED)
    assert len(x.early) == 7 * 3 and {r.key.split(".")[1] for r in x.early} == {"avg50"}
    assert {r.key for r in x.stay_exits} == {f"{b}.{w}.{m}" for (b, m), ws in stay.COMPARED.items() for w in ws} and x.stay_dips
    assert all(r.return_pct == pytest.approx(rule_return(b, r.key), abs=0.06) for r in x.stay_exits)
    assert all(0 <= r.back_pct + r.fell_pct <= 100.1 for r in x.stay_dips)
    assert [r.key for r in x.stay_holds] == [k for k, _ in stay.HOLD_WAYS] and len({r.buys for r in x.stay_holds}) == 1
    for m in x.money:  # the base is the row of the same combination
        assert m.returns[1] == pytest.approx(rule_return(b, m.key), abs=0.06)


def test_luck_check_replays_with_other_picks():
    # 30 calls on one evening, money for a few: only the strongest stock wins, so random picks do worse
    stocks = []
    for k in range(30):
        end = [(130, 131, 129, 130)] * 30 if k == 29 else [(100, 101, 80, 81)] * 30
        e, days = stock([(100, 101, 99, 100)] * 70 + end, {60: ["buy", 100.0, 90.0, 120.0, 200.0, "s", k / 30]}, {}, f"S{k:02d}")
        e["rules"], e["strong"] = {}, {"lead": e["signals"]}
        stocks.append(e)
    p = FLAT.model_copy(update={"max_new_trades_day": 1})
    x = lab.Lab()
    row = report.rule_row(BY_KEY[lab.WATCHED[0]], stocks, days[50:], lab.AMOUNT, p, [], {d: strong.BIT["nifty50"] for d in days})
    lab._luck(x, stocks, days[50:], p, {d: strong.BIT["nifty50"] for d in days}, [row])
    luck = x.luck[0]
    assert luck.key == lab.WATCHED[0] and luck.return_pct == row.return_pct > 0
    assert luck.order.won_pct < 30 and luck.order.low < 0 and luck.order.low <= luck.order.middle <= luck.order.high
    assert 50 < luck.missed.won_pct < 100  # the winner is among the missed calls about 1 time in 5
    again = lab.Lab()
    lab._luck(again, stocks, days[50:], p, {d: strong.BIT["nifty50"] for d in days}, [row])
    assert again.luck == x.luck


def test_the_job_tries_the_combinations_only_when_something_changed(monkeypatch):
    monkeypatch.setattr(job, "FIRST_PASS_DAYS", 20)
    monkeypatch.setattr(signals, "KEEP_DAYS", 40)
    monkeypatch.setattr(lab, "PERIODS", (3,))
    st, cs, kw = three_stocks()
    bs = BundleStore()
    first = job.run(st, cs, bs, **kw)
    assert first["combinations_updated"] and first["results"] == {}  # only the 3 month period here
    monkeypatch.setattr(lab, "PERIODS", (3, 12))
    bs.save("lab", {})
    assert set(job.run(st, cs, bs, **kw)["results"]) >= {"nifty500 12m"}
    assert len(bs.load("lab")["results"]["nifty500:12"]["levers"]) == len(regimes.LEVERS)  # worked out in a run of its own, then merged
    real = lab.extra
    monkeypatch.setattr(lab, "extra", lambda *a: 1 / 0)
    bs.save("lab", {})
    broken = job.run(st, cs, bs, **kw)
    assert broken["combinations_updated"] and "market nifty500" in broken["notes"] and set(broken["results"]) >= {"nifty500 12m"}
    monkeypatch.setattr(lab, "extra", real)
    monkeypatch.setattr(lab, "PERIODS", (3,))
    bs.save("lab", {})
    job.run(st, cs, bs, **kw)
    assert set(bs.load("lab")["results"]) == {f"{u}:3" for u in job.INDICES}
    assert not job.run(st, cs, bs, **kw)["combinations_updated"]
    app.dependency_overrides[get_bundle_store] = lambda: bs
    try:
        assert TestClient(app).get("/api/backtest?months=3&rules=wide.atr3.breadth").json()["rules"] == "wide.atr3.breadth"
    finally:
        app.dependency_overrides.pop(get_bundle_store)


def test_dips_of_a_fallen_stock():
    def bars(path):
        return [p * 1.001 for p in path], [p * 0.999 for p in path], path
    # high 100, dips at 85, 75, 70 with a bounce after each; the bounce to 76 after 72 is a higher low, not a dip
    path = [90, 100, 92, 85, 90, 80, 75, 80, 70, 74, 72, 76, 101, 95]
    got = setups.dips(*bars(path))
    assert [(i, n) for i, n, _, _ in got] == [(4, 1), (7, 2), (9, 3)] and all(peak == pytest.approx(100.1) for *_, peak in got)
    assert setups.dips(*bars([100, 98, 96, 101, 103])) == []  # never fell 10%
    # after a new high the count starts again
    assert [n for _, n, _, _ in setups.dips(*bars([*path, 80, 85]))] == [1, 2, 3, 1]


def test_signs_of_a_bottom():
    # 70 days near 100, a fall to 70, a bounce, then a slower fall to a slightly lower low and a turn up
    path = [100.0] * 70 + [100 - 3 * i for i in range(1, 11)] + [73, 76, 78, 77, 76, 75, 74, 73, 72, 71, 70.2, 69.6, 73.5]
    bars = [(p, p * 1.01, p * 0.99, p) for p in path]
    s, days = stock(bars, {})
    s["v"] = [1000.0] * len(days)
    got = setups.bottoms(s, 64)
    assert days[-1] in got["div"]
    assert not any(got[e].get(d) for e in setups.ENTRIES for d in days[:78])  # not fallen 20% yet
    for buys in got.values():
        for d, (_, price, stop, _, goal, _) in buys.items():
            i = days.index(d)
            low = min(s["l"][70:i + 1])
            assert stop == pytest.approx(low * setups.UNDER, abs=0.01) and price <= stop / (1 - setups.MAX_RISK) + 0.01 and goal == pytest.approx(101)
    # heavy selling that closes well off the low
    s["v"][79], s["c"][79], s["h"][79], s["l"][79] = 5000.0, 72.0, 73.0, 69.0
    assert days[79] in setups.bottoms(s, 64)["vol"]
    # a year of trading around 70 makes it a busy level; the same turn without it is not one
    assert not got["vp"]
    old = [(p, p * 1.01, p * 0.99, p) for p in [70.0, 70.5] * 60 + [70 + i for i in range(0, 31, 3)]]
    s2, days2 = stock(old + bars, {})
    s2["v"] = [1000.0] * len(days2)
    assert setups.bottoms(s2, 64)["vp"]


def test_rsi():
    assert setups.rsi([float(i) for i in range(20)])[-1] == 100 and setups.rsi([float(-i) for i in range(20)])[-1] == 0
    assert setups.rsi([1.0, 2.0] * 20)[-1] == pytest.approx(50, abs=5) and setups.rsi([1.0] * 5) == [None] * 5


def test_slippage_and_no_leftover_trades():
    bars = [(100, 101, 99, 100)] * 3 + [(100, 101, 80, 85)] * 2
    e, days = stock(bars, {0: ["buy", 100.0, 90.0, None, 200.0, "s"]})
    t = simulate([e], days, 100_000, FLAT, slippage_pct=1).trades[0]
    assert t.entry == pytest.approx(101) and t.exits[0]["price"] == pytest.approx(89.1)
    # the second stock could only be bought with a small rest of the money
    p = FLAT.model_copy(update={"max_position_pct": 80})
    two = [stock([(100, 101, 99, 100)] * 4, {0: ["buy", 100.0, 99.0, None, 200.0, "s"]}, sym=x)[0] for x in "AB"]
    r = simulate(two, days[:4], 10_000, p)
    assert len(r.trades) == 1 or min(t.shares for t in r.trades) * 2 >= max(t.shares for t in r.trades)


def test_a_fallen_stock_is_not_sold_for_being_under_its_average():
    fall = [(200 - 2 * i, 201 - 2 * i, 198 - 2 * i, 199 - 2 * i) for i in range(50)]  # to about 100
    up = [(101 + i, 103 + i, 100 + i, 102 + i) for i in range(40)]
    down = [(141 - 5 * i, 142 - 5 * i, 135 - 5 * i, 136 - 5 * i) for i in range(8)]
    e, days = stock(fall + up + down, {50: ["buy", 102.0, 95.0, None, 160.0, "s"]})
    t = simulate([e], days[50:], 100_000, FLAT, exit="avg20").trades[0]
    assert t.reason == "average" and t.closed > days[88]
    g = simulate([e], days[50:], 100_000, FLAT, exit="goal").trades[0]
    assert g.final == 160.0


def test_momentum_ranking_buys_the_steadiest_risers_and_holds_them_until_they_drop():
    days, stocks, rnd = [d.isoformat() for d in weekdays(330)], {}, random.Random(3)
    for k in range(30):  # the higher k, the faster the rise; the swings are alike
        p, e = 100.0, signals.blank(f"S{k:02d}")
        for i, _ in enumerate(days):
            p *= 1 + 0.0002 * k * (-1 if k == 29 and i > 290 else 1) + rnd.gauss(0, 0.004)
            for x, y in zip("ohlcv", (p, p * 1.002, p * 0.998, p, 1000.0)):
                e[x].append(y)
        e.update(first=days[0], days=days, done=days)
        stocks[f"I{k}"] = e
    rising = {d: 1000.0 + i for i, d in enumerate(days)}
    market = strong.enrich(stocks, rising)
    rule = BY_KEY["mom.rank.all"]
    views = report.views_of(list(stocks.values()), rule, days[0], market)
    first = min(d for v in views for d in v["signals"])
    bought = {v["symbol"] for v in views if first in v["signals"]}
    assert len(bought) == strong.MOM_BUY and "S28" in bought and "S02" not in bought and days.index(first) >= strong.YEAR
    r = simulate(views, days[days.index(first) - 1:], 100_000, exit=rule.exit, slots=rule.slots)
    start = [t for t in r.trades if t.opened == days[days.index(first) + 1]]
    assert len(start) == 10 and all(8_500 < t.shares * t.entry <= 10_100 for t in start)  # equal parts, on one day
    assert {t.reason for t in r.trades} <= {None, "rank"}
    for t in r.trades:
        if t.reason == "rank":
            assert not 0 < next(v for v in views if v["symbol"] == t.symbol)["rank"][days[days.index(t.closed) - 1]] <= strong.MOM_KEEP

    # the Nifty under its 200-day average for some weeks: everything is sold, and bought again after it
    weak = days[285:300]
    market = strong.enrich(stocks, {d: 1.0 if d in weak else v for d, v in rising.items()})
    rule = BY_KEY["momw.cash200.all"]
    views = report.views_of(list(stocks.values()), rule, days[0], market)
    r = simulate(views, days[250:], 100_000, exit=rule.exit, slots=rule.slots)
    out = {t.closed for t in r.trades if t.reason == "cash"}
    assert len(out) == 1 and weak[0] <= min(out) <= weak[6]
    held = lambda d: sum(t.opened <= d and (t.closed or "9") > d for t in r.trades)
    assert held(weak[-1]) == 0 and held(weak[0]) == 10 and held(days[310]) == 10


def test_extra_money_is_never_read_as_profit():
    e, days = stock([(100, 101, 99, 100)] * 40, {5: ["buy", 100.0, 90.0, None, 200.0, "s"]})
    when = {days[8]: True, days[20]: False}
    p = FLAT.model_copy(update={"max_position_pct": 100})
    base = simulate([e], days, 100_000, p)
    r = simulate([e], days, 100_000, p, extra=(50_000, when))
    assert r.flows == {days[8]: 50_000, days[20]: -50_000} and r.curve[-1] == base.curve[-1]
    assert dict(r.curve)[days[8]] == dict(base.curve)[days[8]] and dict(r.curve)[days[9]] == pytest.approx(dict(base.curve)[days[9]] + 50_000)
    # money that is in a stock comes out only when it is sold
    late, _ = stock([(100, 101, 99, 100)] * 30 + [(80, 81, 79, 80)] * 10, {10: ["buy", 100.0, 99.0, None, 200.0, "s"], 8: ["limit", 50.0, 49.0, None, 99.0, "z"]})
    r = simulate([late], days, 100_000, p, extra=(100_000, when), exit="three")
    assert sum(r.flows.values()) == pytest.approx(0) and min(r.flows.values()) < 0


def test_long_history_is_fetched_once_and_again_after_a_split():
    cs, asked, today = MemoryCandleStore(), [], date(2026, 12, 23)
    full = walk(1, 700)
    past = lambda f=1.0: [c.model_copy(update={k: getattr(c, k) * f for k in ("open", "high", "low", "close")}) for c in full]
    factor = [1.0]

    def fetch(key, start, end):
        asked.append((key, start, end))
        return [c for c in past(factor[0]) if start <= signals.ist_day(c) <= end]

    cs.save("I", "1d", full[-300:-1])
    h = job.LongHistory(cs, today, fetch)
    first = h.load("I")
    assert len(first) > 600 and asked[0][1] == today - timedelta(days=signals.HISTORY_YEARS * 366) and h.load("I") == first and len(asked) == 1
    cs.save("I", "1d", [full[-1]])  # the next evening's candle comes from the live data
    assert h.load("I")[-1] == full[-1] and len(asked) == 1
    factor[0] = 0.5
    cs.save("I", "1d", past(0.5)[-300:], replace=True)
    assert h.load("I")[0].close == pytest.approx(first[0].close / 2) and len(asked) == 2
    assert len(cs.load("I", "1d")) == 300  # the live candles are left alone

    def down(*a):
        raise RuntimeError("no answer")

    cs.save("J", "1d", full[-300:])
    broken = job.LongHistory(cs, today, down)
    assert broken.load("J") == cs.load("J", "1d") and broken.failed


# ---------- good companies bought cheaply ----------

def years(profits=(60, 70, 85, 100), sales=(500, 600, 700, 800), cash=(50, 60, 70, 80)) -> list[list]:
    return [[f"{2023 + i}-03-01", *x] for i, x in enumerate(zip(sales, profits, cash))]


def fell_and_turned(**value) -> dict:
    """260 quiet sessions at 100, a fall to 60, 30 sessions there, then a slow rise."""
    c = [100.0] * 260 + [100 - 2 * i for i in range(1, 21)] + [60.0] * 50 + [60 + 0.5 * i for i in range(1, 41)]
    days = [d.isoformat() for d in weekdays(len(c))]
    return {"symbol": "X", "days": days, "o": c, "h": [x * 1.01 for x in c], "l": [x * 0.99 for x in c], "c": c, "v": [1e6] * len(c), "signs": [strong.KNOWN] * len(c),
            "events": {}, "value": {"shares": 100_000_000, "sector": "Metals", "lender": False, "years": years(), **value}}


def test_results_count_only_once_they_are_public():
    r = value_test.Reader(fell_and_turned())
    before, after = r.days.index("2026-06-12"), r.days.index("2026-06-15")
    assert r.pe[before] == pytest.approx(1000 / 85 * r.c[before] / 100) and r.pe[after] == pytest.approx(1000 / 100 * r.c[after] / 100)
    good = lambda **k: value_test.Reader(fell_and_turned(**k)).good[-1]
    assert good() and not good(years=years(profits=(60, 70, 85, 80))) and not good(years=years(cash=(50, 60, 70, 40)))
    assert good(years=years(cash=(50, 60, 70, -40)), lender=True) and not good(years=years()[-1:])
    assert not good(years=years()[:2])  # nothing newer for over a year


def test_low_and_turned():
    r = value_test.Reader(fell_and_turned())
    assert not any(r.low[:265]) and r.low[300] and sum(r.turned) == 1
    i = r.turned.index(True)
    assert i >= 330 and r.c[i] < (r.top[i] + r.bottom[i]) / 2 and not r.up[i]


def valued_market(n: int = 30, bars: int = 520) -> dict:
    stocks, nifty = market_of(n, bars)
    rnd = random.Random(2)
    for s in stocks.values():
        s["value"] = {"shares": int(1e7 * rnd.uniform(1, 30)), "sector": rnd.choice(["A", "B"]), "lender": False, "years": years() if rnd.random() < 0.7 else years(profits=(60, 90, 80, 70))}
    return {"stocks": stocks, "indices": {"nifty500": list(stocks)}, "nifty": nifty, "market": strong.enrich(stocks, nifty)}


def test_value_reads_never_use_later_prices():
    b = valued_market(8)
    for s in b["stocks"].values():
        whole, keep = value_test.Reader(s), 430
        cut = value_test.Reader({**s, **{x: s[x][:keep] for x in ("days", *"ohlcv", "signs")}})
        for k in ("pe", "good", "bad", "low", "turned", "up", "top", "bottom"):
            assert getattr(cut, k) == getattr(whole, k)[:keep]


def test_value_test_next_to_the_live_setup():
    b = valued_market()
    rows, days, _ = report.period(b, 12, "nifty500")
    x = value_test.run(rows, days, lab.AMOUNT, RiskParams(), b["market"], BY_KEY[settings.live_rule], 2)
    live = run_test(b, 12, "nifty500", lab.AMOUNT)
    assert x.covered == "30/30" and (x.joined[0].return_pct, x.joined[0].trades) == (round(live.return_pct, 1), live.trades)
    assert len(x.money) == len(value_test.BASKETS) + len(value_test.WAYS) + 1 and len(x.joined) == len(x.money)
    assert {r.key for r in x.money if r.trades} >= {"cheap.rank", "good.rank", "random.rank", "fallen.high"} and x.ahead
    m = value_test.Market(rows)
    held = value_test.basket(m, days, lambda k, r, i: r.pe[i])
    first = value_test.months(days)[1]
    ranked = sorted((v["rank"][first], v["symbol"]) for v in held if v["rank"].get(first))
    pes = [m.readers[k].pe[m.at[k][first]] for _, k in ranked]
    assert pes == sorted(pes) and sum(first in v["signals"] for v in held) == min(value_test.LISTED, len(ranked))


def test_bought_low_is_sold_at_the_goal_or_on_bad_results():
    s = fell_and_turned()
    m = value_test.Market([s])
    r = m.readers["X"]
    i = r.turned.index(True)
    view = lambda way: value_test.bought_low(m, [("X", i)], way, True)
    dear, high = (view(w)[0]["signals"][r.days[i]] for w in ("dear", "high"))
    assert r.c[i] < dear[4] < high[4] == pytest.approx(101) and dear[2] == pytest.approx(r.c[i] * 0.75, abs=0.01)
    late = [{**v, "rank": {r.days[i + 3]: 0}} for v in view("high")]
    t = simulate(late, r.days[i:], 100_000, RiskParams(), 0, "goal", 0.0, value_test.SLOTS).trades[0]
    assert t.closed == r.days[i + 4] and t.shares * t.entry == pytest.approx(10_000, rel=0.02)


def test_share_counts_are_read():
    text = "Trade Date,Symbol,Series,Security Name,Issue Size,Market Cap(Rs.)     \n23 DEC 2026,AAA,EQ,A LTD  ,Listed ,  \n23 DEC 2026,BBB,EQ,B LTD ,          35286502, 1 \n23 DEC 2026,BBB,E1,B LTD , 5, 1\n"
    assert nse_eod.parse_share_counts(text) == {"BBB": 35286502}


def test_results_are_read_a_part_at_a_time_and_keep_their_first_figures():
    bs, asked = BundleStore(), []
    hist = lambda x: [{"period": f"Mar {2026 - i}", "value": v} for i, v in enumerate(x)]
    answer = {"sales": [800, 700, 600, 500]}

    def get(isin, what, **p):
        asked.append(isin)
        if isin == "I2":
            return None
        return {"cash_flow": [{"category": "operating", "history": hist([80, 70])}]} if what == "cash-flow" else {
            "income_statement": [{"category": "revenue", "history": hist(answer["sales"])}, {"category": "net_profit", "history": hist([100, 85, 70, 60])}]}

    def shares(d):
        if d.day == 24:
            raise nse_eod.NotPublished("later")
        return {"S0": 10}

    members, day, notes = {f"I{i}": f"S{i}" for i in range(3)}, date(2026, 12, 24), {}
    data, more = results.collect(bs, members, day, get, shares, None, notes, requests=2)
    assert more and asked == ["I0", "I0"] and data["shares"] == {"S0": 10} and data["years"]["I0"][0] == ["2023-03-01", 500.0, 60.0, None]
    data, more = results.collect(bs, members, day, get, shares, None, notes)
    assert not more and data["years"]["I0"][-1] == ["2026-03-01", 800.0, 100.0, 80.0] and data["years"]["I2"] == [] and notes["results"] == "2 of 3 companies, 0 to read"
    asked.clear()
    assert results.collect(bs, members, day, get, shares, None, notes) == (data, False) and not asked
    answer["sales"] = [999, 999, 999, 999]
    data, _ = results.collect(bs, members, day + timedelta(days=90), get, lambda d: {"S0": 10}, None, notes)
    assert asked and data["years"]["I0"][-1][1] == 800.0

    def refuse(*a, **k):
        raise upstox.UpstoxError("Error 429")

    data, more = results.collect(BundleStore(), members, day, refuse, shares, None, notes)
    assert not more and "429" in notes["results"]
    stocks = {"I0": {"symbol": "S0"}, "I1": {"symbol": "S1"}}
    assert results.attach(stocks, {"I0": results.LENDERS}, bs.load("results")) == 1 and stocks["I0"]["value"]["lender"]
