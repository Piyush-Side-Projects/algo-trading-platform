"""The company checks behind Radar, answered by the app. Three come from the results at Upstox (read by the growth job), two from the
files companies send to NSE (growth/filings.py, growth/reports.py), one from the news watch (growth/news.py).

An answer is True, False or None. None means not known yet: it is shown as open and stops a buy, it never counts as passed. An open
check can be ticked by hand after reading the filing; one that failed can't. NSE lists no older files, so for most stocks the pledge
check comes from public stock pages (pledges.py) until the first shareholding filing after January 2027 and, where growth/reports.py has
no report, the auditor check from the yearly accounts in May.

Store:  PICKFIG <SYMBOL>  the results      PICK <SYMBOL>  his ticks      PICKSTATE ACCOUNT  when the setup started, and the account's peak"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any

from app.cloud.store import Store, now_iso, strip_keys
from app.data import upstox
from app.growth import book
from app.growth.figures import CASH_YEAR, LENDER, OTHER_INCOME, Company, Get
from app.picks.pledges import FETCHED

log = logging.getLogger(__name__)
FIGURES, HAND, STATE = "PICKFIG", "PICK", "PICKSTATE"
GROWTH = 10  # %: the last quarter's sales and profit against a year ago
READ_AGAIN = 7  # days
OLD_QUARTER = 80  # days from a quarter's end to a filing: results come within 60, so a longer gap means a newer quarter was filed
READING = 1  # raise it when `figures` reads differently

FROM_RESULTS = ("growth", "cash", "one_off")
OPEN = {
    "growth": "Last quarter's growth is not known yet",
    "cash": "Not known yet whether its profit comes in as cash",
    "one_off": "Not known yet whether a one-time gain made the profit",
    "auditor": "The auditor's word on the yearly accounts is not read yet",
    "pledge": "Not known yet whether the promoters pledged shares",
}
SEEN = {"growth": "Last quarter's sales and profit grew", "cash": "Its profit comes in as cash", "one_off": "No one-time gain made the profit",
        "auditor": "The auditor had no objections to the yearly accounts", "pledge": "Promoters have no shares pledged"}  # what his tick says
LOOK = {"growth": "Quarterly results", "cash": "Cash flow in the yearly results", "one_off": "Other income in the results", "auditor": "Audit report with the March results",
        "pledge": "Shareholding pattern"}

_NSE = "https://nsearchives.nseindia.com/corporate/"
_CLEAN = {"ok": True, "as_of": "2026-03-31", "text": "The auditor had no objections to the accounts of the year to 31 Mar 2026"}
# Read by hand on 24 Dec 2026, until NSE's next files answer them.
SEED: dict[str, dict[str, dict]] = {
    "SANSERA": {"auditor": {**_CLEAN, "link": _NSE + "ixbrl/INTEGRATED_FILING_INDAS_159526_21052026064108_iXBRL_WEB.html"},
                "pledge": {"ok": True, "as_of": "2026-09-30", "text": "Promoters had no shares pledged on 30 Sep 2026",
                           "link": "https://trendlyne.com/equity/share-holding/658068/SANSERA/latest/sansera-engineering-ltd"}},
    "SYRMA": {"auditor": {**_CLEAN, "link": _NSE + "ixbrl/INTEGRATED_FILING_INDAS_156794_11052026231010_iXBRL_WEB.html"},
              "pledge": {"ok": True, "as_of": "2026-09-30", "text": "Promoters had no shares pledged on 30 Sep 2026",
                         "link": "https://trendlyne.com/equity/share-holding/995074/SYRMA/latest/syrma-sgs-technology-ltd"}},
    "DIACABS": {"auditor": {"ok": False, "as_of": "2026-03-31", "text": "The auditor could not confirm the value of its plant and machinery in the accounts of the year to 31 Mar 2026",
                            "link": _NSE + "DIACABS_23072026175627_CFS2026.pdf"}},
}
# What would prove the case wrong, where it was looked up. Every other stock gets the lines all of them share (rules.wrong_if).
WRONG_IF = {
    "SANSERA": "its aircraft, defence and chip sales stay below ₹550 crore in the year to March 2027, or its debt rises without new orders",
    "SYRMA": "its operating margin is below 10% for the year to March 2027, or the circuit board plant slips past September 2027",
}


# ---------- the results ----------

def figures(isin: str, price: float, get: Get, today: date, known: dict | None = None) -> dict[str, Any]:
    c = Company(isin, price, get, today=today, known=known)
    c._growth()
    c._cash()
    c._quarter()
    c._business()
    said, sector = {x["key"]: x for x in c.checks}, c.out.get("sector") or ""
    up, gain, quarter = c.out.get("quarter_sales"), c.out.get("quarter_profit"), c.out.get("quarter")
    when = f"{date.fromisoformat(quarter):%b %Y} quarter" if quarter else "Last quarter"
    checks = {
        "growth": {"ok": None, "text": OPEN["growth"]} if up is None or gain is None
        else {"ok": up >= GROWTH and gain >= GROWTH, "text": f"{when}: sales {up:+.0f}%, profit {gain:+.0f}% on a year ago ({GROWTH}% needed)"},
        "cash": {"ok": None, "text": "A lender: cash against profit says nothing here. Look at its bad loans"} if LENDER.search(sector)
        else {"ok": said["cash"]["ok"], "text": said["cash"]["text"]},
        "one_off": {"ok": said["other_income"]["ok"], "text": said["other_income"]["text"]},
    }
    return {"checks": checks, "quarter": quarter, "sector": sector, "raw": c.out.get("raw"), "reading": READING, "read": now_iso()}


def refresh(store: Store, rows: list[dict], get: Get, now: datetime) -> dict:
    """Results of the stocks whose numbers pass, the strongest first. `get` stops the run when its requests are used up; the next run goes on."""
    have, out = book.by_symbol(store, FIGURES), {"read": 0, "failed": 0, "left": 0}
    before = (now - timedelta(days=READ_AGAIN)).astimezone(timezone.utc).isoformat()
    waiting = {r["sk"].removeprefix("DUE#"): r["since"] for r in store.query(book.STATE) if r["sk"].startswith("DUE#") and r.get("since")}
    today = now.astimezone(timezone.utc).date().isoformat()

    def stale(sym: str) -> bool:
        old, filed = have.get(sym) or {}, waiting.get(sym)
        if old.get("reading") != READING or old.get("read", "") < before:
            return True
        # New results were filed and Upstox still had the quarter before when it was read: ask again, once a day.
        return bool(filed and old.get("quarter")) and old["read"][:10] < today and (date.fromisoformat(filed) - date.fromisoformat(old["quarter"])).days > OLD_QUARTER
    due = [r for r in sorted((r for r in rows if r.get("pick")), key=lambda r: (not r["pick"]["strong"], r["symbol"])) if stale(r["symbol"])]
    out["left"] = len(due)
    for r in due:
        old = have.get(r["symbol"]) or {}
        try:
            new = figures(r["isin"], r.get("close") or 0.0, get, now.date(), old.get("raw"))
        except upstox.UpstoxError as e:
            log.warning("results of %s: %s", r["symbol"], e)
            out["failed"] += 1
            continue
        book.save(store, FIGURES, r["symbol"], new)
        out["read"] += 1
        out["left"] -= 1
    return out


# ---------- all the checks of a stock ----------

class Answers:
    """Everything stored about the companies, read once for a whole list."""

    def __init__(self, store: Store) -> None:
        self.figures, self.filed, self.hand, self.fetched = (book.by_symbol(store, pk) for pk in (FIGURES, book.FILED, HAND, FETCHED))
        self.news = book.news(store)
        self.pledged = store.get(STATE, "PLEDGED") or {}

    def checks(self, symbol: str) -> list[dict]:
        ticked = (self.hand.get(symbol) or {}).get("ticks") or {}
        results = (self.figures.get(symbol) or {}).get("checks") or {}
        filed = {**SEED.get(symbol, {}), **{k: v for k, v in ((self.filed.get(symbol) or {}).get("checks") or {}).items() if k in ("auditor", "pledge")}}
        site = self.fetched.get(symbol) or {}
        if "as_of" in site and site["as_of"] > (filed.get("pledge") or {}).get("as_of", ""):  # a filing of the same quarter wins
            filed["pledge"] = site
        out = []
        for key in OPEN:
            c = (results if key in FROM_RESULTS else filed).get(key) or {}
            ok = c.get("ok")
            row = {"key": key, "ok": ok, "text": c.get("text") or OPEN[key], "link": c.get("link"), "look": LOOK[key]}
            if key == "pledge" and ok is None and site.get("tried"):
                row.update(text="The promoter pledge couldn't be fetched. The app tries again twice a day", sites=site["tried"])
            if key == "pledge" and symbol in (self.pledged.get("symbols") or []):
                row.update(ok=False, text=f"NSE listed it for a very high pledge on {_day(self.pledged['as_of'])}", link=None)
                row.pop("sites", None)
            elif ok is None and key in ticked:
                row.update(ok=True, by="you", text=f"{SEEN[key]}. You checked it on {_day(ticked[key])}")
                row.pop("sites", None)
            out.append(row)
        waiting = book.to_review(self.news.get(symbol, []))
        out.append({"key": "news", "ok": not waiting, "text": f"Read this filing first: {waiting[0]['title']}" if waiting else "No bad news waiting to be read"})
        return out


def save_pledged(store: Store, symbols: set[str], as_of: str) -> None:
    """NSE's daily list of very high pledges can only fail a stock: not being on it doesn't mean nothing is pledged."""
    book.save(store, STATE, "PLEDGED", {"symbols": sorted(symbols), "as_of": as_of})


def _day(iso: str) -> str:
    d = date.fromisoformat(iso[:10])
    return f"{d.day} {d:%b %Y}"


def tick(store: Store, symbol: str, key: str, on: bool) -> None:
    old = dict((store.get(HAND, symbol) or {}).get("ticks") or {})
    old.pop(key, None)
    book.save(store, HAND, symbol, {"symbol": symbol, "ticks": {**old, key: now_iso()} if on else old})


# ---------- the account ----------

def account(store: Store, equity: float | None = None, today: date | None = None) -> dict[str, Any]:
    """When the setup started and the most the account was worth since, moved up by `equity`."""
    old = strip_keys(store.get(STATE, "ACCOUNT") or {})
    new = {"start": old.get("start") or (today or date.today()).isoformat(), "peak": max(old.get("peak") or 0, equity or 0)}
    if new != old:
        book.save(store, STATE, "ACCOUNT", new)
    return new


def restart_peak(store: Store, equity: float) -> None:
    """He looked at the setup after a pause, or took money out: measure from the account as it is now."""
    book.save(store, STATE, "ACCOUNT", {**account(store), "peak": equity})
