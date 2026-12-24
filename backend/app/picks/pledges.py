"""Promoter pledges from public stock pages, for the checks no NSE file answers yet (growth/filings.py reads those).

One stock at a time and one page after another: the first site that gives a figure is believed, the next one is only asked when it fails.
Nothing is done to get around a refusal: a site that blocks the app is left alone for a day. Without a figure the check stays open and
the panel says which site blocked and which failed. Sites whose terms forbid automated reading (DalalOS, Tapetide, Chart Galaxy, Fund
Tracker India, QuarterMark, looked up on 25 Dec 2026) and NSE's own website are left out.

Store:  PICKPLEDGE <SYMBOL>  the answer, or what each site said      PICKSTATE SITES  {rest: {site: until}}"""
from __future__ import annotations

import html
import json
import logging
import re
import time
import urllib.error
import urllib.request
from calendar import monthrange
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote, unquote

from app.cloud.store import Store
from app.growth import book

log = logging.getLogger(__name__)
FETCHED, STATE = "PICKPLEDGE", "PICKSTATE"
A_RUN = 4  # stocks, every 5 minutes
PAUSE = 2.0  # seconds before each page
TIMEOUT = 12
SPARE = 60  # seconds left in the job when no new stock is started: the pages of one stock take less
REST = timedelta(days=1)  # a site that blocked the app
RETRY = timedelta(hours=12)  # a stock no site answered for
READ_AGAIN = timedelta(days=30)  # pledges can change between two quarters
FILED_BY = 21  # days after a quarter in which the shareholding has to be filed
UA = "algo-desk/1.0 (personal use)"
BLOCKS = {401, 403, 407, 429, 451}
WALL = re.compile(r"<title>[^<]*(?:attention required|just a moment|access denied|are you a robot|captcha|security check|forbidden)", re.I)
Page = Callable[[str], tuple[str, str]]  # address -> (address it ended at, text)


class Blocked(Exception):
    """The site refuses the app."""


class Failed(Exception):
    """No answer, or none that can be read."""


def fetch(url: str) -> tuple[str, str]:
    time.sleep(PAUSE)
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html"}), timeout=TIMEOUT) as res:
            return res.geturl(), res.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        if e.code in BLOCKS or WALL.search(e.read(20_000).decode("utf-8", "replace")):
            raise Blocked(f"{e.code}") from e
        raise Failed(f"{e.code}") from e
    except (OSError, ValueError) as e:  # no connection, too slow, cut off
        raise Failed(str(e)) from e


# ---------- the sites: each gives (quarter or None, promoters' % of the company, % of that pledged) ----------

Figure = tuple[date | None, float, float]


def _month(text: str) -> date:
    d = datetime.strptime(text.strip(), "%b %Y")
    return date(d.year, d.month, monthrange(d.year, d.month)[1])


def finology(symbol: str, name: str, page: Page) -> tuple[str, Figure]:
    url, text = page(f"https://ticker.finology.in/company/{quote(symbol, safe='')}")
    table = _found(re.search(r"<h4>\s*Promoter Pledging %\s*</h4>.*?</table>", text, re.S), text)[0]
    row = _found(re.search(r"<td[^>]*>\s*([A-Z][a-z]{2} \d{4})\s*</td>\s*<td[^>]*>\s*([\d.]+)\s*%?\s*</td>\s*<td[^>]*>\s*([\d.]+)", table), text)
    return url, (_month(row[1]), float(row[2]), float(row[3]))


def trendlyne(symbol: str, name: str, page: Page) -> tuple[str, Figure]:
    url, text = page(f"https://trendlyne.com/equity/{quote(symbol, safe='')}/stock-page/")
    at = re.fullmatch(r"https://trendlyne\.com/equity/(\d+)/([^/]+)/([^/]+)/", url)
    if not at or unquote(at[2]) != symbol:
        raise _why(text)
    # The stock page leaves the figure out for some companies; the shareholding page gives it for all that have promoters.
    url, text = page(f"https://trendlyne.com/equity/share-holding/{at[1]}/{at[2]}/latest/{at[3]}/")
    head, newest = json.loads(html.unescape(_found(re.search(r'data-promoterBarChart="([^"]*)"', text), text)[1]))[:2]
    column = {h: i for i, h in enumerate(head) if isinstance(h, str)}
    day = re.sub(r"^([A-Z][a-z]{2}) \d{1,2}, ", r"\1 ", newest[0])  # "Oct 30, 2025": a change within the quarter
    return url, (_month(day), float(newest[column["Promoter Holding (%)"]]), float(newest[column["Pledges as % of promoter shares (%)"]]))


def moneyworks(symbol: str, name: str, page: Page) -> tuple[str, Figure]:
    """Its page wants the company's name in the address, and doesn't say which quarter the figure is from."""
    slug = re.sub(r"[^a-z0-9]+", "-", re.sub(r"\b(?:limited|ltd)\b\.?", "", name.lower())).strip("-")
    if not slug:
        raise Failed("no name")
    url, text = page(f"https://www.moneyworks4me.com/share-price/{quote(symbol, safe='')}/{slug}-ltd")
    if f"/share-price/{symbol}/" not in unquote(url):  # it sends an unknown address to its front page
        raise _why(text)
    plain = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", text)))
    held = _found(re.search(r"Promoters \(([\d.]+)%\)", plain), text)
    share = _found(re.search(r"Pledged shares as % of Promoter's holding \(%\) \(([\d.]+)%\)", plain), text)
    return url, (None, float(held[1]), float(share[1]))


SITES = {"Finology": finology, "Trendlyne": trendlyne, "MoneyWorks4me": moneyworks}


def _found(m: re.Match | None, text: str) -> re.Match:
    if not m:
        raise _why(text)
    return m


def _why(text: str) -> Exception:
    return Blocked("a wall") if WALL.search(text) else Failed("no figure on the page")


# ---------- one stock ----------

def quarter_due(today: date) -> date:
    """The newest quarter every company must have filed for."""
    d = today - timedelta(days=FILED_BY)
    month = (d.month - 1) // 3 * 3
    return date(d.year, month, monthrange(d.year, month)[1]) if month else date(d.year - 1, 12, 31)


def ask(symbol: str, name: str, now: datetime, rest: dict[str, str], page: Page = fetch) -> dict[str, Any]:
    """The answer of the first site that has one, or what each of them said. Adds sites that block to `rest`."""
    due, said = quarter_due(now.date()), []
    for site, look in SITES.items():
        if rest.get(site, "") > now.isoformat():
            said.append({"site": site, "state": "blocked"})
            continue
        try:
            link, (quarter, held, pledged) = look(symbol, name, page)
            if quarter and quarter < due:
                raise Failed(f"only has {quarter:%b %Y}")
            if not (0 < held <= 100 and 0 <= pledged <= 100):  # a holding of 0 can also be a gap in its data
                raise Failed(f"holding {held}, pledged {pledged}")
        except Blocked as e:
            log.warning("%s blocks the app (%s, %s)", site, symbol, e)
            rest[site] = (now + REST).isoformat()
            said.append({"site": site, "state": "blocked"})
            continue
        except (Failed, ValueError, KeyError, IndexError, TypeError) as e:  # the last four: the page looks different now
            log.warning("pledge of %s at %s: %s", symbol, site, e)
            said.append({"site": site, "state": "failed"})
            continue
        when = f"in {quarter:%b %Y}, says {site}" if quarter else f"by the newest figure of {site}, which gives no date"
        return {"ok": pledged == 0, "as_of": (quarter or due).isoformat(), "link": link, "read": now.isoformat(),
                "text": f"Promoters had {'no' if pledged == 0 else f'{pledged:g}% of their'} shares pledged {when}"}
    return {"tried": said, "read": now.isoformat()}


# ---------- a few stocks a run ----------

def refresh(store: Store, now: datetime | None = None, page: Page = fetch, seconds_left: Callable[[], float] | None = None) -> dict:
    """Stocks whose numbers pass and that no filing answers, the strongest first."""
    now = now or datetime.now(timezone.utc)
    have, filed = book.by_symbol(store, FETCHED), book.by_symbol(store, book.FILED)
    rest = dict((store.get(STATE, "SITES") or {}).get("rest") or {})
    due, before = quarter_due(now.date()).isoformat(), dict(rest)
    out: dict[str, Any] = {"read": 0, "failed": [], "left": 0}

    def wanted(sym: str) -> bool:
        if (((filed.get(sym) or {}).get("checks") or {}).get("pledge") or {}).get("as_of", "") >= due:
            return False
        old = have.get(sym)
        if not old:
            return True
        fresh = READ_AGAIN if old.get("as_of", "") >= due and not old.get("tried") else RETRY
        return datetime.fromisoformat(old["read"]) + fresh <= now
    rows = [r for r in store.latest_scan()[1] if r.get("pick") and wanted(r["symbol"])]
    # The ones never asked for go first, so that a stock no site knows can't hold up the others.
    rows.sort(key=lambda r: (r["symbol"] in have, not r["pick"].get("strong"), r["symbol"]))
    out["left"] = len(rows)
    for r in rows[:A_RUN]:
        if seconds_left and seconds_left() < SPARE:
            break
        sym = r["symbol"]
        isin = store.isin_for(sym)
        name = r.get("name") or (store.instrument(isin) or {}).get("name") if isin else r.get("name")
        new = ask(sym, name or "", now, rest, page)
        if "tried" in new:
            out["failed"].append(sym)
            new = {**{k: v for k, v in (have.get(sym) or {}).items() if k in ("ok", "as_of", "link", "text")}, **new}  # an older answer stands, with its date
        else:
            out["read"] += 1
        book.save(store, FETCHED, sym, new)
        out["left"] -= 1
    if rest != before:
        book.save(store, STATE, "SITES", {"rest": rest})
    if resting := [s for s in SITES if rest.get(s, "") > now.isoformat()]:
        out["blocked_by"] = resting
    return out
