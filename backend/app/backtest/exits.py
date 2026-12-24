"""Selling under a moving average, one evening at a time. The replay (simulate.py) and the live calls (calls/breakout.py) both
use this function, so a live trade is sold on exactly the evening the test would have sold it."""
from __future__ import annotations

from app.backtest.strong import LAGS_NIFTY, LAGS_SECTOR, NIFTY_DOWN

AVERAGE = {"avg20": 20, "avg50": 50, "weak50": 50, "alone50": 50}  # the way to sell -> days of its average
LAGS = LAGS_NIFTY | LAGS_SECTOR
IN_A_ROW = 2  # weekly closes under the 40-week average (strong.weeks_under) that end a trade under the slow ways to sell, as for multibaggers (growth/hold.py)


def average_at(closes: list[float], i: int, n: int) -> float:
    last = closes[max(0, i + 1 - n):i + 1]
    return sum(last) / len(last)


def is_under(closes: list[float], i: int, n: int) -> bool:
    return closes[i] < average_at(closes, i, n)


def average_exit(exit: str, closes: list[float], i: int, bought_today: bool, above: bool, against: int) -> tuple[bool, bool]:
    """(sell at the next open, has closed above the average) after the close of bar i. `above`: the second value of the evening
    before; `against`: the stock next to the Nifty 50 and its sector that evening (strong.against)."""
    n = AVERAGE[exit]
    under = is_under(closes, i, n)
    if bought_today:
        above = i > 0 and not is_under(closes, i - 1, n)
    allowed = against & LAGS == LAGS if exit == "weak50" else not against & NIFTY_DOWN if exit == "alone50" else True
    # a fallen stock is bought under its average: that counts only once it has closed above
    return under and above and allowed, above or not under
