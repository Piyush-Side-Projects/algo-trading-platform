"""Yearly results and share counts for the value test (value_test.py): sales, profit and operating cash of the last 4 years from Upstox,
the number of shares from NSE's daily file. Results are read a share at a time, because Upstox allows 2,000 requests in 30 minutes, and
again every READ_AGAIN days. A year once stored keeps its first figures, as they were known then."""
from __future__ import annotations

import time
from collections.abc import Callable
from datetime import date, timedelta

from app.backtest.store import BundleStore
from app.data import nse_eod, upstox
from app.growth.figures import YEAR_OLD, Get, series

READ_AGAIN, EMPTY_AGAIN = 60, 7  # days
REQUESTS = 500  # in one run
GIVE_UP = 5  # failures in a row
LENDERS = "Financial Services"  # NSE's industry
SHARES_BACK = 7  # days to look back for the last file with share counts


def years_of(isin: str, get: Get, today: date) -> tuple[list[list], int]:
    """([[first day of the year's last month, sales, profit, operating cash or None], ...], requests). Rupees in crore."""
    asked = 0
    for kind in ("consolidated", "standalone"):  # as growth/figures.py: a company without subsidiaries fills only the second
        asked += 1
        rows = (get(isin, "income-statement", type=kind, time_period="yearly", fs="true") or {}).get("income_statement")
        sales, profit = series(rows, "category", "revenue"), dict(series(rows, "category", "net_profit"))
        if sales and sales[-1][0] >= today - timedelta(days=YEAR_OLD):
            cash = dict(series((get(isin, "cash-flow", type=kind, fs="true") or {}).get("cash_flow"), "category", "operating"))
            return [[d.isoformat(), v, profit[d], cash.get(d)] for d, v in sales if d in profit], asked + 1
    return [], asked


def collect(bundles: BundleStore, members: dict[str, str], today: date, get: Get | None, shares: Callable[[date], dict[str, int]] | None,
            stop_at: float | None, notes: dict[str, str], requests: int = REQUESTS) -> tuple[dict, bool]:
    """({"years": isin -> years, "shares": symbol -> count}, more to read in the next run). members: isin -> symbol."""
    data = {"read": {}, "years": {}, "shares": {}, "shares_day": "", **(bundles.load("results", fresh=True) or {})}
    if get is None:
        return data, False
    changed, failed, why = False, 0, ""
    if data["shares_day"] < (today - timedelta(days=1)).isoformat():
        for back in range(SHARES_BACK):
            day = today - timedelta(days=back)
            try:
                data["shares"], data["shares_day"], changed = shares(day), day.isoformat(), True
                break
            except nse_eod.NotPublished:
                continue
            except (nse_eod.NseError, OSError) as e:
                notes["share counts"] = str(e)[:120]
                break
    old = lambda i: (today - timedelta(days=READ_AGAIN if data["years"].get(i) else EMPTY_AGAIN)).isoformat()
    todo = [i for i in sorted(members, key=lambda i: data["read"].get(i, "")) if data["read"].get(i, "") <= old(i)]
    left = len(todo)
    for isin in todo:
        if requests <= 0 or failed >= GIVE_UP or stop_at is not None and time.monotonic() > stop_at:
            break
        try:
            new, asked = years_of(isin, get, today)
        except upstox.UpstoxError as e:
            requests, failed, why = requests - 1, failed + 1, str(e)[:120]
            if any(c in why for c in ("Error 401", "Error 403", "Error 429")):
                failed = GIVE_UP
            continue
        requests, failed, changed = requests - asked, 0, True
        kept = {y[0]: y for y in data["years"].get(isin, [])}
        data["years"][isin] = sorted({**{y[0]: y for y in new}, **kept}.values())
        data["read"][isin] = today.isoformat()
        left -= 1
    if changed:
        bundles.save("results", data)
    notes["results"] = f"{sum(bool(data['years'].get(i)) for i in members)} of {len(members)} companies, {left} to read" + (f", failed: {why}" if why else "")
    return data, left > 0 and failed < GIVE_UP and not why


def attach(stocks: dict[str, dict], sectors: dict[str, str], data: dict) -> int:
    """Gives every stock what value_test.Reader needs. Returns how many have it."""
    n = 0
    for isin, s in stocks.items():
        years, shares, sector = data["years"].get(isin) or [], data["shares"].get(s["symbol"]), sectors.get(isin, "")
        s["value"] = {"shares": shares, "years": years, "sector": sector, "lender": sector == LENDERS}
        n += bool(years and shares)
    return n
