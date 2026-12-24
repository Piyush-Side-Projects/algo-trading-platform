"""Company filings between results: a big order, an auditor who quits, a new pledge. Read from the RSS files NSE publishes on
nsearchives.nseindia.com, for every stock on Radar or the Multibagger list and every stock held.

The announcements file holds only the current day, so it is read every 30 minutes. Each filing about a followed stock is stored
once and gets a level from its words:

- serious: something that can break the case for the company. Alert "review now", and no buy alert until he has read it.
- good: an order, new capacity, a better rating. Alert. An order known to be small next to yearly sales is only stored.
- minor: everything else worth keeping. No alert. Routine paperwork is left out.

Words can mislead, so an alert always links to the filing and asks him to read it. Nothing is sold by this file."""
from __future__ import annotations

import hashlib
import logging
import re
import urllib.error
import xml.etree.ElementTree as ET
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

from app.cloud.store import Store, now_iso
from app.data import nse_eod
from app.growth import book
from app.market_calendar import is_trading_day

log = logging.getLogger(__name__)
IST = timezone(timedelta(hours=5, minutes=30))
RSS = "https://nsearchives.nseindia.com/content/RSS/"
FEEDS = {"announcements": "Online_announcements.xml", "pledges": "Sast_Regulation31.xml", "results": "Integrated_Filing_Financials.xml"}
SHARES = "Shareholding_Pattern.xml"  # for filings.py only
NAMES_URL = "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"
SMALL_ORDER = 0.05  # of last year's sales
BIG_PENALTY = 0.01
SILENT_HOURS = 24  # no feed read for this long: say so

# "SEBI (LODR) Regulations, 2015" stands in nearly every filing and says nothing.
_LAW = re.compile(r"(?:regulations?|reg\.?)\s+\d+[^.;|]{0,60}?\bof\b|(?:sebi|securities\s+and\s+exchange\s+board\s+of\s+india)\s*\([^)]*\)[^.;|]{0,40}?regulations?(?:,?\s*\d{4})?"
                  r"|sebi\s+(?:lodr|listing|master|circular)[^.;|]{0,60}", re.I)
_NOT = re.compile(r"\b(?:no|not|nil|without|any)\s+(?:\w+\s+){0,3}(?:default|fraud)\w*|non[- ]?default", re.I)
_LEAVES = r"(?:resign|cessation|step(?:s|ped)? down|vacat|relinquish|quit)"
_AUDITOR = r"(?:statutory auditor|(?<!secretarial )(?<!cost )(?<!internal )auditor)"
_BOSS = r"(?:chief financial officer|\bcfo\b|chief executive|\bceo\b|managing director)"


def _near(a: str, b: str, gap: int = 90) -> str:
    return rf"(?:{a}.{{0,{gap}}}{b}|{b}.{{0,{gap}}}{a})"


SERIOUS = [(k, re.compile(p, re.I), t) for k, p, t in [
    ("auditor", _near(_LEAVES, _AUDITOR), "The auditor is leaving"),
    ("fraud", r"\bfraud|forensic|siphon|misappropriat|embezzl", "Fraud or a forensic audit is mentioned"),
    ("raid", r"search and seizure|\braid(?:s|ed)?\b|enforcement directorate|central bureau of investigation|\bcbi\b|" + _near("income[- ]tax", r"\bsearch"), "A raid or criminal investigation"),
    ("sebi", _near(r"(?:\bsebi\b|securities and exchange board of india)", r"(?:show cause|penalt|debar|restrain|adjudicat|interim order|settlement|final order|investigat)"), "SEBI action"),
    ("insolvency", r"insolvency|winding[- ]up|liquidator|\bcirp\b", "Insolvency or winding-up case"),
    ("default", r"\bdefault(?:s|ed)?\b.{0,80}(?:pay|loan|interest|debenture|bank|borrow|principal)|(?:pay|loan|interest|debenture|principal).{0,60}\bdefault", "A missed payment on debt"),
    ("rating", r"downgrad", "Credit rating cut"),
    ("boss", _near(_LEAVES, _BOSS), "The finance head or chief executive is leaving"),
    ("accident", r"\b(?:major |massive )?(?:fire|explosion)\b.{0,60}(?:plant|factory|unit|premises|facility|site)|(?:suspen|shut ?down|closure|lock ?out).{0,60}(?:operations|plant|factory|production)", "Work stopped or an accident"),
]]
GOOD = [(k, re.compile(p, re.I), t) for k, p, t in [
    ("order", r"(?:receiv|receipt|secur|bag(?:s|ged)|award|win(?:s|ning)?\b|\bwon\b).{0,80}\b(?:orders?|contracts?|letter of (?:award|intent|acceptance)|\bloa\b)|(?:orders?|contracts?).{0,40}(?:received|secured|awarded|bagged|won)", "New order"),
    ("capacity", r"commence(?:d|ment)?.{0,60}(?:commercial )?(?:production|operations)|commission(?:ed|ing).{0,60}(?:plant|unit|line|facility|capacity)|capacity expansion", "New capacity"),
    ("rating_up", r"upgrad.{0,60}rating|rating.{0,60}upgrad", "Credit rating raised"),
]]
MINOR = re.compile(r"order|acqui|rating|auditor|director|key managerial|allot|preferential|warrant|pledge|litigation|joint venture|agreement|credit", re.I)
LEGAL_ORDER = re.compile(r"action\(s\) taken|orders? passed|\bgst\b|tax demand|assessment order|penalty|court|tribunal", re.I)
_MONEY = re.compile(r"(?:₹|\brs\.?|\binr)\s*([\d,]+(?:\.\d+)?)\s*(crores?|crs?\b|lakhs?|lacs?|millions?|mn\b|billions?|bn\b)?", re.I)
_UNIT = {"cr": 1, "la": 0.01, "mi": 0.1, "mn": 0.1, "bi": 100, "bn": 100}


def amount(text: str) -> float | None:
    """The largest rupee amount in the text, in crore."""
    out = []
    for n, unit in _MONEY.findall(text):
        try:
            v = float(n.replace(",", ""))
        except ValueError:
            continue
        x = v * _UNIT[unit.lower()[:2]] if unit else v / 1e7
        if x >= 0.01:
            out.append(x)
    return max(out, default=None)


def crore(x: float) -> str:
    return f"₹{x:,.0f} crore" if x >= 10 else f"₹{x:.2g} crore"


def classify(text: str, year_sales: float | None = None) -> tuple[str, str, str] | None:
    """(level, kind, what it is in a few words), or None for routine paperwork."""
    clean = " ".join(_NOT.sub(" ", _LAW.sub(" ", " ".join(text.split()))).split())
    for kind, pattern, title in SERIOUS:
        if pattern.search(clean):
            return "serious", kind, title
    money = amount(clean)
    share = money / year_sales if money and year_sales else None
    size = "" if not money else f" of {crore(money)}" + (f", {share:.0%} of last year's sales" if share and share >= 0.01 else "")
    if LEGAL_ORDER.search(clean):
        if share and share >= BIG_PENALTY:
            return "serious", "penalty", f"A tax or legal order{size}"
        return "minor", "legal", f"Tax or legal order{size}"
    for kind, pattern, title in GOOD:
        if pattern.search(clean):
            if kind == "order":
                return ("minor" if share is not None and share < SMALL_ORDER else "good"), kind, title + size
            return "good", kind, title
    return ("minor", "other", "") if MINOR.search(clean) else None


def parse(raw: bytes) -> list[dict]:
    out = []
    for item in ET.fromstring(raw).iter("item"):
        text, _, subject = (item.findtext("description") or "").partition("|SUBJECT:")
        try:
            at = datetime.strptime((item.findtext("pubDate") or "").strip(), "%d-%b-%Y %H:%M:%S").replace(tzinfo=IST)
        except ValueError:
            continue
        out.append({"company": (item.findtext("title") or "").strip(), "link": (item.findtext("link") or "").strip(),
                    "text": " ".join(text.replace("|", " ").split()), "subject": " ".join(subject.split()), "at": at.isoformat()})
    return out


_PLACE = re.compile(r"/corporate/(?:xbrl/)?([A-Z0-9&-]+)_")


def match(item: dict, names: dict[str, str]) -> str | None:
    """The followed stock a filing is about. `names`: symbol -> company name. The company name decides; the symbol at the start of
    the file name helps when a name is not known."""
    title = nse_eod._norm_name(item["company"])
    by_name = {nse_eod._norm_name(n): s for s, n in names.items() if n}
    if title in by_name:
        return by_name[title]
    m = _PLACE.search(item["link"])
    return m.group(1) if m and m.group(1) in names else None


def fetch(name: str) -> list[dict]:
    try:
        return parse(nse_eod._get(RSS + (SHARES if name == "shares" else FEEDS[name]), timeout=30))
    except (urllib.error.URLError, TimeoutError, OSError, ET.ParseError) as e:
        raise nse_eod.NseError(f"{name}: {e}") from e


def companies() -> dict[str, dict]:
    """Symbol -> {"name", "isin", "series"} of every company on NSE's main board, from its official list."""
    import csv
    import io

    try:
        raw = nse_eod._get(NAMES_URL, timeout=15).decode("utf-8", "replace")
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise nse_eod.NseError(f"company list: {e}") from e
    out = {}
    for row in csv.DictReader(io.StringIO(raw)):
        row = {k.strip(): (v or "").strip() for k, v in row.items() if k}
        if row.get("SYMBOL") and row.get("ISIN NUMBER"):
            out[row["SYMBOL"]] = {"name": row.get("NAME OF COMPANY", ""), "isin": row["ISIN NUMBER"], "series": row.get("SERIES", "")}
    if len(out) < 500:
        raise nse_eod.NseError(f"company list looks wrong ({len(out)} rows)")
    return out


def names_of(store: Store, symbols: list[str], load: Callable[[], dict[str, dict]] = companies) -> dict[str, str]:
    """Symbol -> company name, saved with the ISIN the first time, so prices and figures can be read for it too."""
    out, table = {}, None
    rows = book.followed(store)
    for s in symbols:
        isin = store.isin_for(s)
        name = ((store.instrument(isin) or {}).get("name") if isin else "") or ""
        if not (isin and name):
            if table is None:
                try:
                    table = load()
                except nse_eod.NseError as e:
                    log.warning("%s", e)
                    table = {}
            if s in table:
                name = table[s]["name"]
                store.save_instrument(table[s]["isin"], symbol=s, name=name)
        out[s] = name or (rows.get(s) or {}).get("name") or ""
    return out


def read(store: Store, held: list[str], now: datetime, get: Callable[[str], list[dict]] = fetch,
         load: Callable[[], dict[str, dict]] = companies, watched: list[str] | tuple = ()) -> dict:
    """One round through the feeds. `watched`: the stocks on Radar and Opportunity."""
    names = names_of(store, list(dict.fromkeys([*book.followed(store), *watched, *held])), load)
    figures = book.by_symbol(store, book.FIGURES)
    notes, items_read, matched, new = {}, {}, 0, 0
    for feed in FEEDS:
        try:
            items = get(feed)
        except nse_eod.NseError as e:
            notes[feed] = f"not read: {e}"[:200]
            continue
        items_read[feed] = len(items)
        # Companies file every trading day, so an empty file then means its format changed, not a quiet day.
        empty = feed == "announcements" and not items and is_trading_day(now.astimezone(IST).date())
        notes[feed] = "read, but no filings were found in it" if empty else "ok"
        for item in items:
            sym = match(item, names)
            if sym:
                matched += 1
                new += _store(store, feed, sym, item, (figures.get(sym) or {}).get("year_sales"), sym in held)
    old = book.state(store, "NEWS")
    ok = notes.get("announcements") == "ok"
    checked = now_iso() if ok else old.get("checked")
    book.save(store, book.STATE, "NEWS", {"checked": checked, "tried": now_iso(), "first": old.get("first") or now_iso(), "feeds": notes})
    since = checked or old.get("first")
    if not ok and since and now - datetime.fromisoformat(since) > timedelta(hours=SILENT_HOURS):
        store.add_alert("data", "Company news is not being read", f"NSE's announcements could not be read for a day. {notes['announcements']}. "
                        "Check your stocks' filings by hand until this is fixed.", dedupe=f"growthnews#silent#{now.astimezone(IST).date()}")
    return {"followed": len(names), "items": items_read, "matched": matched, "new": new, "feeds": notes}


def _store(store: Store, feed: str, sym: str, item: dict, year_sales: float | None, held: bool) -> bool:
    if feed == "results":
        level, kind, title = "minor", "results", "Results filed"
    elif feed == "pledges":
        # The feed names only the promoter, not whether shares were pledged or freed.
        level, kind, title = "serious", "pledge", "Promoter pledge filing: a new pledge or a release"
    else:
        found = classify(f"{item['subject']}. {item['text']}", year_sales)
        if found is None:
            return False
        level, kind, title = found
    title = title or item["subject"] or "Company filing"
    key = hashlib.sha1((item["link"] or item["text"]).encode()).hexdigest()[:12]
    link = item["link"] if item["link"].startswith("https://") else None
    row = {"symbol": sym, "at": item["at"], "level": level, "kind": kind, "title": title, "text": item["text"][:600], "link": link}
    if not book.add_news(store, row, key):
        return False
    if feed == "results" and not book.state(store, f"DUE#{sym}").get("since"):
        book.save(store, book.STATE, f"DUE#{sym}", {"since": item["at"][:10]})
    alert(store, row, held)
    return True


def alert(store: Store, n: dict, held: bool) -> None:
    """One alert per stock, kind and day: a company often files the same thing twice."""
    dedupe = f"growthnews#{n['symbol']}#{n['kind']}#{n['at'][:10]}"
    said = f" {n['text'][:220]}" if n["text"] else ""
    if n["level"] == "serious":
        do = "You hold it. Read the filing today: sell if it breaks your trust in the accounts or the people." if held \
            else "You don't hold it. Read the filing before you buy: it can't become a buy until you mark it as read."
        store.add_alert("growth_review", f"{n['symbol']}: review now. {n['title']}", do + said, symbol=n["symbol"], dedupe=dedupe, link=n.get("link"))
    elif n["level"] == "good":
        do = "Good for what you hold. Nothing to do." if held else "Not a buy on its own: a buy call comes in the evening if its price is strong and every check has passed."
        store.add_alert("growth_news", f"{n['symbol']}: {n['title'][0].lower()}{n['title'][1:]}", do + said, symbol=n["symbol"], dedupe=dedupe, link=n.get("link"))
