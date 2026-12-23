"""Sorts every stock into one of four lists from its Daily 7-stage read (video 31) and the OTE leg behind it.

- Opportunity: price is in the buy zone now. A bullish setup has passed stages 1-5 (bias, levels, time, trap,
  confirmation), and the last close sits inside the OTE zone (or an entry has filled and is still open, above the stop
  and below T1).
- Radar: in range, waiting. The bullish bias holds and a leg with an OTE zone exists, but price is still above the zone
  (or the trap / confirmation hasn't printed yet). The zone is where a Kite price alert goes.
- Basing: no setup yet. The stock is accumulating near its range low, so it is worth watching for a sweep of the low.
  It has no buy zone or readiness score, so no Kite price alert is set.
- Universe: everything else, with the reason it isn't on the other lists.

Cash delivery can't short, so bearish setups never reach Radar or Opportunity.

Market phase on top: a stock in a phase that blocks new buys (Daily markdown or clear distribution, Weekly markdown)
drops to Universe with that reason, and a Universe stock accumulating near its range low goes on Basing.
A setup whose demand zone has been broken (a close below it, not yet taken back) drops from Opportunity to Radar.
"""
from __future__ import annotations

from datetime import timedelta, timezone

from app.analysis.pipeline import AnalysisResult

IST = timezone(timedelta(hours=5, minutes=30))
LISTS = ("opportunity", "radar", "basing", "universe")  # best first
SETUP_FIELDS = ("passed", "first_failed", "zone_low", "zone_high", "entry", "stop", "t1", "final", "final_tag", "r_final", "ote_state", "outcome")
DEAD_STATES = {"invalidated", "missed", "shallow", "against_bias"}
CLOSED_OUTCOMES = {"stopped", "final", "t1_then_be"}


def classify(res: AnalysisResult, lookback: int = 20) -> dict:
    row = _classify(res, lookback)
    ph = getattr(res, "phase", None)
    if ph is None:
        return row
    if ph.current is not None:
        row.update(phase=ph.current.phase, phase_confidence=ph.current.confidence, phase_reason=ph.current.reason)
    if ph.higher is not None:
        row["phase_higher"] = ph.higher.phase
    if ph.aggression is not None:
        row["aggression"] = ph.aggression.side
    zr = getattr(res, "zone_read", None)
    if zr is not None:
        row.update(zone_state=zr.state, zone_label=zr.label)
    if zr is not None and zr.hold_buy and row["list"] == "opportunity":
        row["list"], row["reason"] = "radar", zr.hold_buy + "."
    if ph.buy_block and row["list"] != "universe":
        row["list"], row["reason"] = "universe", ph.buy_block
    elif ph.basing and not ph.buy_block and row["list"] == "universe" and ph.current is not None:
        cur = ph.current
        for k in SETUP_FIELDS:  # left over from a bearish, finished or rejected setup: not this stock's readiness
            row.pop(k, None)
        row["list"] = "basing"
        row["reason"] = f"Accumulating ₹{cur.range_low:,.2f}–{cur.range_high:,.2f}, price near the low: watch for a sweep of the low."
    return row


def _classify(res: AnalysisResult, lookback: int = 20) -> dict:
    c = res.candles
    last, prev = c[-1], c[-2] if len(c) > 1 else c[-1]
    row: dict = {
        "symbol": res.symbol, "list": "universe", "close": last.close,
        "change_pct": round((last.close - prev.close) / prev.close * 100, 2) if prev.close else 0.0,
        "as_of": last.ts.astimezone(IST).date().isoformat(), "htf_trend": res.htf_trend, "reason": "",
    }
    st = res.seven_stage.current
    if st is None or st.sweep_index < len(c) - lookback:
        row["reason"] = f"No liquidity sweep in the last {lookback} candles."
        return row
    row.update(passed=st.passed, first_failed=st.first_failed)
    if st.direction != "bullish":
        row["reason"] = "Bearish setup: delivery can't short."
        return row
    if any(s.stage == "bias" and s.status == "fail" for s in st.stages):
        row["reason"] = st.blocker or "Higher-timeframe bias unclear."
        return row
    o = next((x for x in res.ote.setups if x.id == st.ote_id), None)
    if o is None:
        row["reason"] = st.blocker or "No qualifying leg yet, so no buy zone."
        return row
    zone_low, zone_high = sorted(o.zone)
    row.update(zone_low=round(zone_low, 2), zone_high=round(zone_high, 2), entry=round(o.limit_entry, 2), stop=o.stop,
               t1=o.t1, final=o.final, final_tag=getattr(o, "final_tag", None), r_final=o.r_final, ote_state=o.state, outcome=o.outcome)
    if o.state in DEAD_STATES or o.outcome in CLOSED_OUTCOMES or last.close <= o.stop:
        row["reason"] = f"Setup over ({o.state}, {o.outcome})."
        return row
    if st.first_failed == "risk":
        row["reason"] = st.blocker or "Reward to the final target is under the minimum."
        return row
    through_confirmation = st.first_failed in (None, "entry")
    in_zone = zone_low <= last.close <= zone_high
    open_entry = o.state == "entry" and o.outcome == "open" and o.stop < last.close < o.t1
    if through_confirmation and (in_zone or open_entry):
        row["list"] = "opportunity"
        row["reason"] = ("Entry filled, trade open." if open_entry and not in_zone
                         else f"In the buy zone ₹{zone_low:,.2f}–{zone_high:,.2f} after a sweep and confirmation.")
        return row
    if last.close > zone_high:
        row["list"] = "radar"
        row["reason"] = (f"Waiting for a pullback to ₹{zone_low:,.2f}–{zone_high:,.2f}." if through_confirmation
                         else f"Bias holds; waiting for stage {st.passed + 1} ({st.first_failed}). Zone ₹{zone_low:,.2f}–{zone_high:,.2f}.")
        return row
    row["reason"] = st.blocker or "Price is below the buy zone."
    return row
