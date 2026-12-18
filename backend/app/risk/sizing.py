"""Position sizing rules. Swap or extend these when the risk model is designed."""


def fixed_fraction(equity: float, price: float, fraction: float) -> int:
    """Number of shares worth `fraction` of current equity."""
    if price <= 0 or fraction <= 0:
        return 0
    return int(equity * fraction // price)
