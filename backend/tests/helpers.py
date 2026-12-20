"""Test helper: a trade as the desk sees it. The gate's verdict first; a refused buy is not booked (in real use it
would not have been made, since the call panel shows the block), an allowed one is booked at the feed price."""
from datetime import datetime, timezone

from app.core.models import Order, OrderRequest, OrderStatus
from app.risk.gate import RiskGate


def submit(g: RiskGate, req: OrderRequest, price: float | None = None) -> Order:
    req.symbol = req.symbol.upper()
    why = g.check(req)
    if why:
        if req.plan_id in g.records:
            g.records[req.plan_id].refusals.append(why)
        return Order(**req.model_dump(), id="refused", status=OrderStatus.REJECTED, created_at=datetime.now(timezone.utc),
                     message=f"risk gate: {why}")
    px = price if price is not None else (req.limit_price if req.limit_price else g._data.quote(req.symbol).ltp)
    return g.record_trade(req, px)
