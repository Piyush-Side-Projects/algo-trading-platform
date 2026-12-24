"""Company news that can move a price before the next open: deals, big orders, demergers and approvals, for every stock we scan.

news.py follows only the Multibagger list and what is held, so a deal filed after the close by any other stock was read and thrown
away. Here the same file (it holds only the current day, so it is read every 30 minutes, weekends too) is kept for all scanned stocks,
and on a trading day before the open one alert names those filed since the last close by stocks that are above their 50-day average.

It is a reading list, never a buy call. Tested on 558 such filings, Dec 2024 to Dec 2026 (NSE's daily report zips): the stocks opened
0.75% higher on average, then did 0.3% worse than the Nifty 50 from that open to the close, and worse still over 5 and 20 days. The
filings are kept for RECORD_DAYS because they have exact times, which the zips don't.
"""
from __future__ import annotations

import hashlib
import re
import time as clock
from collections.abc import Callable
from datetime import datetime, time, timedelta

from app.cloud.store import Store
from app.data import nse_eod
from app.growth import news
from app.market_calendar import CLOSE, IST, OPEN, is_trading_day

RECORDS = "CATALYST"
RECORD_DAYS = 1100
READY = time(8, 45)  # the last run before the open is at 8:55
MOST = 8  # names in one alert
KINDS = {"deal": "Buying a company or a stake", "split": "Demerger or merger", "order": "New order", "approval": "Approval", "capacity": "New capacity"}
ORDER = list(KINDS)

# Every shareholding disclosure names the "Substantial Acquisition of Shares and Takeovers" rules: that is not a deal.
_TAKEOVER_LAW = re.compile(r"substantial\s+acquisition\s+of\s+shares(?:\s*(?:and|&)\s*takeovers?)?|\bsast\b", re.I)
_NOT_NEWS = re.compile(r"trading window|newspaper|analyst|investor meet|\besop|\besos|stock option|disclosures? (?:under|of) reg|\binsider\b"
                       r"|to be incorporated|incorporation of|^update-|complet(?:ed|ion)|in furtherance|further to|loss of share"  # own new units, later steps
                       r"|by .{0,40}promoter|shares? by (?:mr|ms|mrs|shri|smt)\b|\bnclt\b|company law tribunal|observation letter|allotment|fractional"
                       r"|(?:terminat|cancel|withdraw|called? off|not proceed)\w*", re.I)
_DEAL = re.compile(r"\bacqui(?:re|res|red|ring|sition)\b|share purchase agreement|\bbuy(?:s|ing)?\b.{0,40}\bstake", re.I)
_LAND = re.compile(r"acqui\w*.{0,40}\b(?:land|plot|office|premises|flat)\b", re.I)
_SPLIT = re.compile(r"\bdemerg|scheme of (?:arrangement|amalgamation)|\bamalgamation\b", re.I)
_APPROVAL = re.compile(r"\busfda\b.{0,80}\bapprov|\bapprov\w*.{0,60}\b(?:usfda|us fda|dcgi|cdsco|\banda\b)", re.I)


def kind_of(text: str) -> str | None:
    clean = " ".join(_TAKEOVER_LAW.sub(" ", " ".join(text.split())).split())
    if _NOT_NEWS.search(clean):
        return None
    found = news.classify(clean)
    if found and found[0] == "serious":
        return None  # bad news is not a reason to look for a buy
    if _SPLIT.search(clean):
        return "split"
    if _DEAL.search(clean) and not _LAND.search(clean):
        return "deal"
    if _APPROVAL.search(clean):
        return "approval"
    return found[1] if found and found[1] in ("order", "capacity") else None


def last_close(now: datetime) -> datetime:
    """The close before `now`: Friday 3:30 PM on a Monday morning."""
    day = now.astimezone(IST).date()
    if now < datetime.combine(day, CLOSE, IST):
        day -= timedelta(days=1)
    while not is_trading_day(day):
        day -= timedelta(days=1)
    return datetime.combine(day, CLOSE, IST)


def read(store: Store, now: datetime, get: Callable[[str], list[dict]] = news.fetch, load: Callable[[], dict[str, dict]] = news.companies) -> dict:
    """Keeps the filings of scanned stocks, then sends the morning alert when it is time."""
    _, rows = store.latest_scan()
    scanned = {r["symbol"]: r for r in rows}
    out: dict = {"scanned": len(scanned), "new": 0}
    try:
        items = get("announcements")
        try:
            table = load()
        except nse_eod.NseError:  # the symbol in the file's address still finds most of them
            table = {}
        by_name = {nse_eod._norm_name(c["name"]): s for s, c in table.items() if s in scanned and c.get("name")}
        for item in items:
            sym = by_name.get(nse_eod._norm_name(item["company"])) or _from_link(item["link"], scanned)
            kind = sym and kind_of(f"{item['subject']}. {item['text']}")
            if kind:
                out["new"] += _keep(store, sym, kind, item)
    except nse_eod.NseError as e:  # news.py warns when the file can't be read for a day
        out["note"] = f"not read: {e}"[:200]
    out["alerted"] = morning(store, now, scanned)
    return out


def _from_link(link: str, scanned: dict) -> str | None:
    m = news._PLACE.search(link)
    return m.group(1) if m and m.group(1) in scanned else None


def _keep(store: Store, sym: str, kind: str, item: dict) -> bool:
    key = hashlib.sha1((item["link"] or item["text"]).encode()).hexdigest()[:12]
    return store.put({"pk": RECORDS, "sk": f"{item['at']}#{key}", "symbol": sym, "at": item["at"], "kind": kind, "text": item["text"][:600],
                      "crore": news.amount(item["text"]), "link": item["link"] if item["link"].startswith("https://") else None,
                      "ttl": int(clock.time()) + RECORD_DAYS * 86400}, only_if_new=True)


def rising(row: dict) -> bool:
    """Above its 50-day average and tradable, by the last scan."""
    ok = {c["key"]: c["ok"] for c in row.get("checks") or []}
    return bool(ok.get("trend") and ok.get("tradable"))


def morning(store: Store, now: datetime, scanned: dict[str, dict]) -> list[str]:
    """One alert before the open of a trading day. Returns the stocks it names."""
    at = now.astimezone(IST)
    if not is_trading_day(at.date()) or not READY <= at.time() < OPEN:
        return []
    since = last_close(now)
    found: dict[str, dict] = {}
    for r in store.query(RECORDS, newest_first=True, limit=1000):
        if datetime.fromisoformat(r["at"]) < since:
            break
        old = found.get(r["symbol"])
        if rising(scanned.get(r["symbol"], {})) and (old is None or ORDER.index(r["kind"]) < ORDER.index(old["kind"])):
            found[r["symbol"]] = r
    if not found:
        return []
    picked = sorted(found.values(), key=lambda r: (ORDER.index(r["kind"]), -(r.get("crore") or 0), r["symbol"]))
    lines = [f"{r['symbol']}: {KINDS[r['kind']].lower()}" + (f", {news.crore(r['crore'])}." if r.get("crore") else ".") for r in picked[:MOST]]
    more = f" And {len(picked) - MOST} more." if len(picked) > MOST else ""
    body = " ".join(lines) + more + " Not a buy call: read the filing, and see how far the price has already jumped at the open: buying these at the open lost money on average."
    names = [r["symbol"] for r in picked]
    sent = store.add_alert("catalyst", f"News since the last close: {_count(len(picked))}", body, symbol=names[0] if len(names) == 1 else None,
                           dedupe=f"catalyst#{at.date()}", link=picked[0]["link"] if len(names) == 1 else None)
    return names if sent else []


def _count(n: int) -> str:
    return "1 stock" if n == 1 else f"{n} stocks"
