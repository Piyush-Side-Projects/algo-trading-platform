"""The Test tab: replay the strategy's calls over a past period with a chosen index and starting amount."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query

from app.api import deps
from app.backtest.lab import Lab
from app.backtest.rules import BY_KEY
from app.backtest.report import TestResult, run_test
from app.backtest.store import BundleStore, get_bundle_store
from app.risk.gate import RiskGate

router = APIRouter(prefix="/api")


@router.get("/backtest", response_model=TestResult)
def backtest(months: int = 12, universe: Literal["nifty50", "nifty100", "nifty250", "nifty500"] = "nifty50",
             amount: float = Query(100_000, ge=1_000, le=1_000_000_000),
             rules: str = "now", bundles: BundleStore = Depends(get_bundle_store),
             g: RiskGate = Depends(deps.fresh_gate)):
    """Uses the risk settings of the Settings tab, as live calls do. "preparing" until the backtest job has read the last
    year of every stock (jobs/backtest.py)."""
    if months not in (3, 6, 12, 24):
        raise HTTPException(422, "months must be 3, 6, 12 or 24")
    if rules not in BY_KEY:
        raise HTTPException(422, "unknown rules")
    b = bundles.load("ready")
    part = bundles.load("building") or {}
    if not b:
        return TestResult(status="preparing", stocks_ready=part.get("stocks_ready", 0), stocks_total=part.get("stocks_total", 0),
                          message="The past year is still being read for each stock. The test opens when that is done.")
    try:
        out = run_test(b, months, universe, amount, g.params, rules)
        lab = (bundles.load("lab") or {}).get("results", {}).get(f"{universe}:{months}")
        if lab and lab.keys() == Lab.model_fields.keys():  # not one saved by older code: the next run replaces it
            out.lab = lab
        if part.get("stocks_ready", 0) < part.get("stocks_total", 0):
            out.updating = f"New results are loading: {part['stocks_ready']} of {part['stocks_total']} stocks ready."
        return out
    except ValueError as e:
        raise HTTPException(409, str(e))
