"""Video 28: liquidity sweep vs real breakout."""
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.analysis.breaks import BreakParams, analyze_breaks, break_examples
from app.analysis.liquidity import LiquidityResult, Pool
from app.analysis.structure import analyze_structure
from app.broker.demo import DemoBroker
from app.core.models import Candle, OrderRequest, Side
from app.data.simulated import SimulatedDataProvider
from app.main import app
from app.risk.gate import RiskGate
from app.risk.management import TargetLeg, TradePlan

T0 = datetime(2026, 1, 1, 3, 45, tzinfo=timezone.utc)  # 9:15 IST; daily candles


def _c(k, o, h, lo, c, v=1000):
    return Candle(ts=T0 + timedelta(days=k), open=o, high=h, low=lo, close=c, volume=v)


def _base(n=25, steady=True):
    cs = [_c(k, 100, 101, 99, 100) for k in range(n - 3)]
    if not steady:
        return cs + [_c(k, 100, 101, 99, 100) for k in range(n - 3, n)]
    k = len(cs)
    return cs + [_c(k, 100, 101, 99, 100.5), _c(k + 1, 100.5, 101, 99.5, 100.8), _c(k + 2, 100.8, 101.2, 99.8, 101.0)]


def _run(cs, kind="swing", level=102.0, side="buy_side", b=25):
    pool = Pool(id=1, side=side, kind=kind, level=level, swing_indexes=[3], touches=2 if kind == "equal" else 1,
                significance="major", start_index=5, start_ts=cs[5].ts, status="swept", end_index=b, end_ts=cs[b].ts)
    ext = analyze_structure(cs, 2)
    internal = analyze_structure(cs, 1)
    return analyze_breaks(cs, 1440, ext, internal, LiquidityResult(pools=[pool], sweeps=[], round_step=0, round_levels=[]),
                          [], None, None, 50, BreakParams()).breaks[0]


def test_sweep_wick_close_back_and_opposite_displacement():
    cs = _base() + [_c(25, 101, 103, 100.5, 100.8), _c(26, 100.8, 101, 96.8, 97), _c(27, 97, 98, 96.5, 97.5), _c(28, 97.5, 98, 97, 97.8)]
    br = _run(cs, kind="equal")
    leans = {s.key: s.lean for s in br.signs}
    assert leans["close"] == "rejection" and leans["follow_through"] == "rejection" and leans["displacement"] == "rejection"
    assert leans["context"] == "rejection"  # equal highs = obvious bait
    assert br.verdict == "sweep" and br.extreme == 103
    assert any("mistake 1" in m for m in br.mistakes) and any("mistake 4" in m for m in br.mistakes)


def test_breakout_strong_close_follow_through_and_retest():
    cs = _base() + [_c(25, 101.2, 104.1, 101, 104), _c(26, 104, 105, 103.5, 104.5), _c(27, 104.5, 105.2, 102.1, 104.8),
                    _c(28, 104.8, 105.6, 104.5, 105.5)]
    br = _run(cs)
    leans = {s.key: s.lean for s in br.signs}
    assert leans["close"] == "acceptance" and leans["follow_through"] == "acceptance"
    assert "retested" in next(s.detail for s in br.signs if s.key == "follow_through")
    assert leans["displacement"] == "acceptance" and leans["timing"] == "acceptance"
    assert br.verdict == "breakout"
    s = br.setup
    assert s.kind == "retest" and s.state == "entry" and s.entry_index == 27 and s.entry == 104.8
    assert s.stop == round(102.1 * 0.999, 2)  # below the retest low with the buffer


def test_mixed_and_developing():
    snap = _base(steady=False) + [_c(25, 101.2, 104.1, 101, 104), _c(26, 104, 104.2, 101, 101.5), _c(27, 101.5, 102, 101, 101.6), _c(28, 101.6, 101.9, 101.2, 101.5)]
    br = _run(snap)
    assert br.verdict == "mixed" and (br.acceptance, br.rejection) == (2, 1)  # strong close + displacement, then snapped back
    fresh = _base() + [_c(25, 101.2, 104.1, 101, 104)]
    br = _run(fresh)
    assert br.verdict == "developing" and br.setup is None


def test_gap_through_level_leans_sweep():
    cs = _base() + [_c(25, 102.5, 103, 100.5, 100.8), _c(26, 100.8, 101, 99, 99.5), _c(27, 99.5, 100, 99, 99.6), _c(28, 99.6, 100, 99, 99.5)]
    t = next(s for s in _run(cs).signs if s.key == "timing")
    assert t.lean == "rejection" and "Gapped" in t.detail


def test_examples_nse_and_original():
    e = break_examples()
    ex1, ex2 = e["examples"]
    assert ex1["original"]["rr"] == 2.8 and ex2["original"]["rr"] == 3.8
    assert ex1["nse"]["rr"] == 2.8 and ex1["nse"]["shares"] == 250 and ex1["nse"]["win_rupees"] == 28000
    assert ex2["nse"]["rr"] == 3.8 and ex2["nse"]["win_rupees"] == 38000 and ex2["nse"]["position"] <= 500000
    assert ex1["nse"]["direction"] == "long"  # delivery can't short: shown the other way up
    assert e["breakout_candle_entry"]["rr"] == 1.4


def test_gate_break_rule():
    d = SimulatedDataProvider()
    g = RiskGate(DemoBroker(d, 1_000_000), d)
    ltp = d.quote("SBIN").ltp
    base = dict(symbol="SBIN", entry=ltp, stop=round(ltp * 0.97, 2), targets=[TargetLeg(price=round(ltp * 1.09, 2), close_pct=100)],
                setup_grade="B", checklist_done=True)
    for side, verdict, word in (("up", "mixed", "mixed"), ("up", "developing", "follow-through"), ("up", "sweep", "swept"),
                                ("down", "breakout", "breakdown")):
        pl = g.create_plan(TradePlan(break_side=side, break_verdict=verdict, **base))
        o = g.place_order(OrderRequest(symbol="SBIN", side=Side.BUY, quantity=1, plan_id=pl.id))
        assert o.status.value == "REJECTED" and word in o.message
        g.cancel_plan(pl.id)
    ok = g.create_plan(TradePlan(break_side="down", break_verdict="sweep", **base))
    assert g.place_order(OrderRequest(symbol="SBIN", side=Side.BUY, quantity=1, plan_id=ok.id)).status.value == "FILLED"


def test_api():
    c = TestClient(app)
    j = c.post("/api/analysis", json={"symbol": "SBIN", "interval": "1d"}).json()
    br = j["breaks"]
    assert len(br["checklist"]) == 5 and len(br["mistakes"]) == 4
    for b in br["breaks"]:
        assert len(b["signs"]) == 5 and b["verdict"] in ("sweep", "breakout", "mixed", "developing")
        if b["setup"] and b["setup"]["entry_index"] is not None:
            assert b["setup"]["entry_index"] > b["index"]  # never the breakout candle itself
    for s in j["confluence"]["setups"]:
        if s["break_verdict"] == "mixed":
            assert any("mixed signs" in r for r in s["reducers"])
    assert any(p["name"] == "majority" for p in c.get("/api/analysis/params").json()["breaks"])
    assert c.get("/api/risk/location").json()["breaks"]["examples"][1]["nse"]["rr"] == 3.8
    assert c.post("/api/analysis", json={"symbol": "SBIN", "interval": "4h", "breaks": {"majority": 4}}).status_code == 200
