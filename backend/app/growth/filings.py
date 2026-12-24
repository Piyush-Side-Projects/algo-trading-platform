"""Three of the checks before a buy, read from the files companies send to NSE: pledged promoter shares (shareholding pattern, every
quarter), the auditor's word on the yearly accounts and deals with the promoters' other firms (results; the deals every half year).

NSE's feeds name only the last 20 files and nothing older can be looked up, so the link of every company's file is kept (`collect`,
every 5 minutes: on the busiest results days hundreds come in). A stock added later then has its files at once. `read` opens the ones of
the stocks on the lists. What a file doesn't say stays a hand check."""
from __future__ import annotations

import logging
import re
import time
import urllib.error
import xml.etree.ElementTree as ET
from collections import defaultdict
from collections.abc import Callable
from datetime import date

from app.cloud.store import Store, now_iso
from app.data import nse_eod
from app.growth import book, news
from app.growth.seed import FILED

log = logging.getLogger(__name__)
FROM = "https://nsearchives.nseindia.com/corporate/xbrl/"
KEEP_DAYS = 500  # a year's accounts, until the next ones are in
FILES_A_RUN = 40
LARGE = 0.10  # deals against sales; SEBI asks shareholders to vote on a deal from here
WRONG = 3  # deals of more than 3 times the sales: amounts typed in the wrong unit
OWN = re.compile(r"subsidiar", re.I)  # the company's own firms
NOT_OWN = re.compile(r"fellow|holding|parent|promoter|common control", re.I)
PAY = re.compile(r"remuneration|salary|sitting fee|dividend|provident|gratuity|superannuation|employee|encash|\bcsr\b|social responsibility", re.I)
PLEDGED = "WhetherAnySharesHeldByPromotersAreEncumbered"
OPINION = "DeclarationOfUnmodifiedOpinionOrStatementOnImpactOfAuditQualification"
HAS_DEALS = "WhetherTheCompanyHasEnteredIntoAnyRelatedPartyTransactionDuringThePeriod"


def _company(name: str) -> str:
    return f"GROWTHFILE#{nse_eod._norm_name(name)}"


def collect(store: Store, get: Callable[[str], list[dict]] = news.fetch) -> dict:
    out = {}
    for kind in ("results", "shares"):
        try:
            items = [i for i in get(kind) if i["link"].startswith(FROM)]
        except nse_eod.NseError as e:
            out[kind] = f"not read: {e}"[:200]
            continue
        new = [store.put({"pk": _company(i["company"]), "sk": f"{i['at']}#{i['link'].removeprefix(FROM)}", "kind": kind, "link": i["link"],
                          "ttl": int(time.time()) + KEEP_DAYS * 86400}, only_if_new=True) for i in items]
        out[kind] = {"files": len(new), "new": sum(new)}
    return out


class Filing:
    """The values of an XBRL file by element name, without namespaces: they change with every version of the forms."""

    def __init__(self, raw: bytes) -> None:
        self.values: dict[str, list[tuple[str, str]]] = defaultdict(list)
        self.periods: dict[str, tuple[date, date]] = {}  # contexts of the whole company with a start and an end
        for e in ET.fromstring(raw):
            name = e.tag.rpartition("}")[2]
            if name == "context":
                parts = {x.tag.rpartition("}")[2]: (x.text or "").strip() for x in e.iter()}
                if "startDate" in parts and "endDate" in parts and not {"typedMember", "explicitMember"} & set(parts):
                    self.periods[e.get("id", "")] = (date.fromisoformat(parts["startDate"]), date.fromisoformat(parts["endDate"]))
            elif e.get("contextRef"):
                self.values[name].append((e.get("contextRef", ""), " ".join((e.text or "").split())))

    def first(self, name: str) -> str:
        return next((v for _, v in self.values.get(name, []) if v), "")

    def sales_of_half_year(self) -> float | None:
        """From the longest period given: the half year itself, or half of the full year."""
        got = [((end - start).days + 1, float(v)) for c, v in self.values.get("RevenueFromOperations", []) if v and c in self.periods
               for start, end in [self.periods[c]] if end.isoformat() == self.first("DateOfEndOfReportingPeriod")]
        days, sales = max(got, default=(0, 0.0))
        return sales * 182.5 / days if days > 150 and sales > 0 else None


def facts(raw: bytes) -> dict[str, dict]:
    """{hand check: {"ok", "text", "as_of"}} for what this file answers."""
    f = Filing(raw)
    out = {}
    if flags := [v.lower() for name, rows in f.values.items() if name.startswith(PLEDGED) for _, v in rows]:
        day = f.first("DateOfReport")
        free = "true" not in flags and "yes" not in flags
        out["pledge"] = {"ok": free, "as_of": day, "text": f"Promoters had {'no' if free else 'some of their'} shares pledged or locked on {_day(day)}"}
    end = f.first("DateOfEndOfReportingPeriod")
    word = f.first(OPINION).lower()
    if "unmodified" in word or "impact" in word:
        clean = "unmodified" in word
        out["auditor"] = {"ok": clean, "as_of": end, "text": f"The auditor had {'no objections' if clean else 'objections'} to the accounts of the year to {_day(end)}"}
    if (deals := _deals(f, end)) is not None:
        out["related"] = deals
    return {k: v for k, v in out.items() if v["as_of"]}


def _day(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d.day} {d:%b %Y}"


def _deals(f: Filing, end: str) -> dict | None:
    said = f.first(HAS_DEALS).lower()
    if said in ("false", "no"):
        return {"ok": True, "as_of": end, "text": f"No deals with related firms in the half year to {_day(end)}"}
    rows: dict[str, dict[str, str]] = defaultdict(dict)
    for key, name in (("who", "NameOfCounterParty"), ("tie", "RelationshipOfTheCounterpartyWithTheListedEntityOrItsSubsidiary"),
                      ("type", "TypeOfRelatedPartyTransaction"), ("amount", "AmountOfRelatedPartyTransactionDuringTheReportingPeriod")):
        for c, v in f.values.get(name, []):
            rows[c][key] = v
    sales = f.sales_of_half_year()
    if not rows or not sales:
        return None
    by: dict[str, float] = defaultdict(float)
    for r in rows.values():
        tie = r.get("tie", "")
        if r.get("amount") and not PAY.search(r.get("type", "")) and not (OWN.search(tie) and not NOT_OWN.search(tie)):
            by[r.get("who", "").title()] += abs(float(r["amount"]))
    share = sum(by.values()) / sales
    if share > WRONG:
        return {"ok": None, "as_of": end, "text": "The amounts of the deals with related firms can't be right in its filing. Check them yourself"}
    most = max(by, key=by.get, default="")
    text = f"Deals with related firms were {share:.0%} of sales in the half year to {_day(end)}"
    return {"ok": share <= LARGE, "as_of": end, "text": text + (f", most with {most}" if most and share > LARGE else "")}


def download(link: str) -> bytes:
    try:
        return nse_eod._get(link, timeout=30)
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise nse_eod.NseError(str(e)) from e


def read(store: Store, get: Callable[[str], bytes] = download) -> dict:
    """Open the files not read yet, oldest first: of the Multibagger list, and of every stock whose numbers pass (app/picks)."""
    known, left, out = book.by_symbol(store, book.FILED), FILES_A_RUN, {"read": 0, "failed": [], "changed": []}
    listed = book.listed(store)
    picks = [{"symbol": r["symbol"], "name": r.get("name"), "stage": "pick"} for r in store.latest_scan()[1] if r.get("pick")]
    kept = {r["symbol"] for r in listed if r["stage"] != "dropped"}
    for row in [*listed, *(p for p in picks if p["symbol"] not in kept)]:
        sym, isin = row["symbol"], store.isin_for(row["symbol"])
        name = row.get("name") or (store.instrument(isin) or {}).get("name") if isin else row.get("name")
        if row["stage"] == "dropped" or not name:
            continue
        have = known.get(sym) or {"checks": FILED.get(sym)}
        checks, seen = dict(have.get("checks") or {}), have.get("seen") or ""
        for item in store.query(_company(name)):
            if item["sk"] <= seen or left <= 0:
                continue
            left -= 1
            try:
                found = facts(get(item["link"]))
            except nse_eod.NseError as e:  # NSE doesn't answer: this file and the later ones wait for the next run
                log.warning("filing of %s: %s", sym, e)
                out["failed"].append(sym)
                break
            except (ET.ParseError, ValueError) as e:  # not readable, now or later
                log.warning("filing of %s can't be read: %s %s", sym, item["link"], e)
                out["failed"].append(sym)
                found = {}
            for key, fact in found.items():
                old = checks.get(key)
                if old and old["as_of"] > fact["as_of"]:  # a late correction of an older one
                    continue
                checks[key] = {**fact, "link": item["link"]}
                if fact["ok"] is False and not (old and old.get("ok") is False):
                    out["changed"].append(f"{sym} {key}")
                    _missed(store, sym, key, fact, item["link"])
            seen = item["sk"]
            out["read"] += 1
        if seen != (have.get("seen") or "") or (sym in FILED and sym not in known):
            book.save(store, book.FILED, sym, {"checks": checks, "seen": seen, "read": now_iso()})
    return out


def _missed(store: Store, sym: str, key: str, fact: dict, link: str) -> None:
    """A tick from before this filing no longer counts."""
    row = book.get(store, sym) or {}
    if key in (row.get("hand") or []):
        book.change(store, sym, hand=[k for k in row["hand"] if k != key])
    if row.get("stage") == "watching":
        store.add_alert("growth_review", f"{sym} misses a check", f"{fact['text']}. Read the filing. It is no longer up for a buy.",
                        symbol=sym, link=link, dedupe=f"growthfiled#{sym}#{key}#{fact['as_of']}")
