"""A company's results from Upstox, turned into checks. The ones a company must pass are Piyush's own screen on screener.in
("Multibagger Screen", rules as of 24 Dec 2026; Screener's terms don't allow copying its pages to another server, so the rules run
here on Upstox data). The others are a closer look (`trap`): shown, never a reason to leave a company out of the search.

Upstox has no borrowings, interest, unpaid bills, unsold stock or pledges, so those stay hand checks (book.HAND_CHECKS). A figure that is missing gives ok = None ("not known"), never a pass or a guess."""
from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any

Get = Callable[..., Any]  # get(isin, what, **params), as app.data.upstox.fundamentals

SALES_GROWTH, QUARTER_SALES, QUARTER_PROFIT, ROCE = 20, 15, 20, 15  # %
CASH_YEAR = 0.5  # last year's operating cash against profit
CASH = 0.7  # trap: the same over 3 years
OTHER_INCOME = 0.2  # trap: of profit before tax
PROMOTERS, PROMOTER_FALL = 40, 1  # %, points in a quarter (trap: in a year)
MAX_PE, PE_TO_GROWTH = 40, 1.5  # the second is a trap
YEAR_OLD, QUARTER_OLD = 460, 200  # days since the period named: older than this, newer results are out somewhere
CAP_FROM, CAP_TO = 1_000, 20_000  # crore
STALLED = 10  # % growth: two quarters in a row under it. One quarter under it moves a stock he doesn't hold off the list
NEEDED = ("sales", "profit", "size", "cash", "quarter")  # these must be known to pass
LENDER = re.compile(r"\bbanks?\b|nbfc|housing finance", re.I)

Series = list[tuple[date, float]]  # oldest first


def number(v: Any) -> float | None:
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    m = re.search(r"-?\d+(?:\.\d+)?", str(v or "").replace(",", ""))
    return float(m.group()) if m else None


def series(rows: Any, key: str, name: str) -> Series:
    row = next((r for r in rows or [] if str(r.get(key, "")).strip().lower() == name.lower()), None)
    out = {}
    for h in (row or {}).get("history") or []:
        v = number(h.get("value"))
        try:
            when = datetime.strptime(str(h.get("period")).strip(), "%b %Y").date()
        except ValueError:  # "TTM"
            continue
        if v is not None:
            out[when] = v
    return sorted(out.items())


def yearly_growth(s: Series) -> float | None:
    """% a year over the last 3 years. None with a loss at either end, or without 4 years."""
    if len(s) < 4 or s[-4][1] <= 0 or s[-1][1] <= 0:
        return None
    return ((s[-1][1] / s[-4][1]) ** (1 / 3) - 1) * 100


def year_ago(s: Series, when: date | None = None) -> float | None:
    """% change of a quarter (the last one by default) against the same quarter a year earlier."""
    if not s:
        return None
    values, when = dict(s), when or s[-1][0]
    now, old = values.get(when), values.get(when.replace(year=when.year - 1))
    return (now / old - 1) * 100 if now is not None and old and old > 0 else None


def since_year_end(quarters: Series, years: Series) -> float | None:
    """% change since the last yearly results against the same months a year before, for when the quarter of a year ago is not given:
    those months = last year less its later quarters. When the last quarter ended the year: that year against the one before."""
    last4 = quarters[-4:]
    if last4 and len(years) > 1 and years[-1][0] == last4[-1][0] and 360 < (years[-1][0] - years[-2][0]).days < 370:
        return (years[-1][1] / years[-2][1] - 1) * 100 if years[-2][1] > 0 else None
    if len(last4) < 4 or not years or not 300 < (last4[-1][0] - last4[0][0]).days + 91 < 400:
        return None
    end, total = years[-1]
    new, old = [v for d, v in last4 if d > end], [v for d, v in last4 if d <= end]
    before = total - sum(old)
    return (sum(new) / before - 1) * 100 if new and old and before > 0 else None


def crore(x: float) -> str:
    return f"₹{x:,.0f} crore"


class Company:
    """Reads one company. `strict` stops at the first check that fails, which saves most of the requests of a full screen."""

    def __init__(self, isin: str, price: float, get: Get, strict: bool = False, today: date | None = None, known: dict | None = None) -> None:
        self.isin, self.price, self.get, self.strict = isin, price, get, strict
        self.today = today or date.today()
        self.known = known or {}  # {"2025-12-01": [sales, profit]} read earlier: Upstox gives only the last 4 quarters
        self.checks: list[dict] = []
        self.out: dict[str, Any] = {}

    def check(self, key: str, ok: bool | None, text: str, trap: bool = False) -> None:
        self.checks.append({"key": key, "ok": ok, "text": text, **({"trap": True} if trap else {})})

    @property
    def failed(self) -> bool:
        return any(c["ok"] is False or c["ok"] is None and c["key"] in NEEDED for c in self.checks if not c.get("trap"))

    def read(self) -> dict[str, Any]:
        for step in (self._growth, self._ratios, self._cash, self._promoters, self._quarter, self._business):
            step()
            if self.strict and self.failed:
                break
        return {**self.out, "checks": self.checks, "passed": not self.failed}

    def _fresh(self, s: Series, days: int) -> bool:
        return bool(s) and s[-1][0] >= self.today - timedelta(days=days)

    def _income(self, period: str) -> dict:
        return self.get(self.isin, "income-statement", type=self.kind, time_period=period, fs="true") or {}

    def _growth(self) -> None:
        for self.kind in ("consolidated", "standalone"):  # without subsidiaries only the second is filled, or the first ends years ago
            data = self._income("yearly")
            sales, self.profit = (series(data.get("income_statement"), "category", k) for k in ("revenue", "net_profit"))
            if self._fresh(sales, YEAR_OLD):
                break
        else:
            sales, self.profit = [], []
        self.sales = sales
        self.out["year"] = sales[-1][0].isoformat() if sales else None
        up, gain = yearly_growth(sales), yearly_growth(self.profit)
        self.gain = gain
        self.out.update(sales_growth=up, profit_growth=gain, year_sales=sales[-1][1] if sales else None)
        self.check("sales", None if up is None else up > SALES_GROWTH, "Sales growth over 3 years is not known" if up is None
                   else f"Sales grew {up:.0f}% a year over 3 years ({SALES_GROWTH}% needed)")
        self.check("profit", None if gain is None or up is None else gain > up,
                   "Profit growth over 3 years is not known, or there was a loss" if gain is None else f"Profit grew {gain:.0f}% a year, {'faster' if up is not None and gain > up else 'not faster'} than sales")
        full = data.get("full_statement")
        pat, eps, before_tax, other = (series(full, "particular", k) for k in ("Profit After Tax", "EPS - Basic", "Profit Before Tax", "Other Income"))
        self.eps = eps[-1][1] if eps else None
        cap = pat[-1][1] / eps[-1][1] * self.price if pat and eps and eps[-1][1] > 0 and pat[-1][1] > 0 and self.price else None
        self.out["market_cap"] = cap
        self.check("size", None if cap is None else CAP_FROM <= cap <= CAP_TO,
                   "Company value is not known" if cap is None else f"Worth about {crore(cap)} ({CAP_FROM:,} to {CAP_TO:,} wanted)")
        share = other[-1][1] / before_tax[-1][1] if other and before_tax and before_tax[-1][1] > 0 else None
        self.check("other_income", None if share is None else share <= OTHER_INCOME,
                   "Other income is not known" if share is None else f"Other income is {share:.0%} of last year's profit ({OTHER_INCOME:.0%} at most)", trap=True)

    def _ratios(self) -> None:
        rows = {str(r.get("name")): number(r.get("company_value")) for r in self.get(self.isin, "key-ratios") or []}
        roce, pe = rows.get("ROCE"), rows.get("P/E") or (self.price / self.eps if self.price and self.eps and self.eps > 0 else None)
        self.check("roce", None if roce is None else roce > ROCE, "Return on capital is not known" if roce is None
                   else f"Earns {roce:.0f}% on its capital ({ROCE}% needed)")
        self.out["pe"] = pe
        self.check("pe", None if pe is None else 0 < pe < MAX_PE, "P/E is not known" if pe is None else f"P/E {pe:.0f} (under {MAX_PE} wanted)")
        if pe and self.gain and 0 < pe < MAX_PE:
            self.check("pe_growth", pe <= PE_TO_GROWTH * self.gain, f"P/E {pe:.0f} against {self.gain:.0f}% profit growth a year ({PE_TO_GROWTH:g} times it at most)", trap=True)

    def _cash(self) -> None:
        data = self.get(self.isin, "cash-flow", type=self.kind, fs="true") or {}
        cash, profit = series(data.get("cash_flow"), "category", "operating")[-3:], dict(self.profit)
        earned = sum(profit.get(d, 0) for d, _ in cash)
        if len(cash) < 3 or not self.profit or cash[-1][0] != self.profit[-1][0] or earned <= 0 or any(d not in profit for d, _ in cash):
            return self.check("cash", None, "Cash against profit is not known")
        share, last = sum(v for _, v in cash) / earned, cash[-1][1]
        of_year = last / self.profit[-1][1] if self.profit[-1][1] > 0 else None
        self.check("cash", None if of_year is None else of_year > CASH_YEAR and share > 0, "Last year's cash against profit is not known" if of_year is None
                   else "Last year more cash went out than came in" if last <= 0 else f"{of_year:.0%} of last year's profit came in as cash ({CASH_YEAR:.0%} needed)")
        self.check("cash_years", share >= CASH, f"{share:.0%} of 3 years' profit came in as cash ({CASH:.0%} wanted)", trap=True)

    def _promoters(self) -> None:
        held = series([{**r, "category": str(r.get("category"))} for r in self.get(self.isin, "share-holdings") or []], "category", "promoters")
        if not held:
            return self.check("promoters", None, "Promoters' share is not known")
        now, change, last = held[-1][1], held[-1][1] - held[0][1], held[-1][1] - held[-2][1] if len(held) > 1 else 0
        moved = "unchanged" if abs(change) < 0.05 else f"{'up' if change > 0 else 'down'} {abs(change):.1f} points"
        self.check("promoters", now > PROMOTERS and last > -PROMOTER_FALL, f"Promoters own {now:.0f}% ({PROMOTERS}% needed){f', down {-last:.1f} points in the last quarter' if last <= -PROMOTER_FALL else ''}")
        self.check("promoters_year", change >= -PROMOTER_FALL, f"Promoters' share {moved} in {len(held)} quarters", trap=True)

    def _quarter(self) -> None:
        chosen = self.kind
        for self.kind in (chosen, "standalone" if chosen == "consolidated" else "consolidated"):
            rows = self._income("quarterly").get("income_statement")
            sales, profit = (series(rows, "category", k) for k in ("revenue", "net_profit"))
            if self._fresh(sales, QUARTER_OLD):
                break
        else:
            sales, profit = [], []
        same, self.kind = self.kind == chosen, chosen
        if same:
            sales, profit = (sorted({**{date.fromisoformat(d): v[i] for d, v in self.known.items() if v[i] is not None}, **dict(s)}.items()) if s else s
                             for i, s in enumerate((sales, profit)))
            self.out["raw"] = {d.isoformat(): [v, dict(profit).get(d)] for d, v in sales[-8:]}
        up, gain, what = year_ago(sales), year_ago(profit), "on a year ago"
        if (up is None or gain is None) and same and sales:
            up, gain, what = since_year_end(sales, self.sales), since_year_end(profit, self.profit), "over the whole year" if self.sales and self.sales[-1][0] == sales[-1][0] else "since the last yearly results, on a year ago"
        self.out["quarters_given"] = len(sales)
        self.out.update(quarter=sales[-1][0].isoformat() if sales else None, quarter_sales=up, quarter_profit=gain,
                        quarters={d.isoformat(): [year_ago(sales, d), year_ago(profit, d)] for d, _ in sales[-4:]})
        name = f"{sales[-1][0]:%b %Y} quarter" if sales else "Last quarter"
        self.check("quarter", None if up is None or gain is None else up > QUARTER_SALES and gain > QUARTER_PROFIT,
                   f"{name}: growth on a year ago is not known" if up is None or gain is None
                   else f"{name}: sales {up:+.0f}%, profit {gain:+.0f}% {what} ({QUARTER_SALES}% and {QUARTER_PROFIT}% needed)")

    def _business(self) -> None:
        sector = (self.get(self.isin, "profile") or {}).get("sector") or ""
        self.out["sector"] = sector
        if LENDER.search(sector):
            self.check("lender", False, "A bank or lender: these checks don't fit it")


def weakened(f: dict) -> str | None:
    """Why new results move a stock off the list: growth nearly gone, or it fails the checks on its return, cash or promoters. A price
    that ran up (P/E, size) is never a reason, and neither is a figure that is not known."""
    slow = [f"{name} {x:+.0f}%" for name, x in (("sales", f.get("quarter_sales")), ("profit", f.get("quarter_profit"))) if x is not None and x < STALLED]
    if slow:
        return f"Growth is nearly gone: {' and '.join(slow)} on a year ago"
    return next((c["text"] for c in f["checks"] if c["ok"] is False and c["key"] in ("roce", "cash", "promoters")), None)


def stalled(quarters: dict[str, list]) -> bool:
    """Sales or profit growth under 10% in both of the last two quarters."""
    last = [quarters[k] for k in sorted(quarters)][-2:]
    return len(last) == 2 and any(all(q[i] is not None and q[i] < STALLED for q in last) for i in (0, 1))
