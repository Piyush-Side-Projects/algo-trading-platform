"""The auditor's opinion read from yearly reports (app/growth/reports.py)."""
import pytest

from app.cloud.store import MemoryStore
from app.data import nse_eod
from app.growth import book, filings, reports
from tests.test_filings import results

YEAR = "We have audited the financial statements for the year ended March 31, 2026.\n"


@pytest.mark.parametrize("text, ok", [
    (YEAR + "Basis for Opinion\nWe conducted our audit", True),
    ("year ended 31st March, 2026\nBASIS FOR OPINION\nan unqualified opinion, not modified", True),
    (YEAR + "Qualified Opinion\nBasis for Qualified Opinion\nBasis for Opinion", False),
    (YEAR + "Basis for\nAdverse Opinion", False),
    (YEAR + "Basis for Opinion\nMaterial Uncertainty Related to Going Concern", None),
    (YEAR + "Basis for Opinion. The auditor of a subsidiary issued a qualified opinion", None),
    (YEAR + "a scan without a word of the auditor", None),
    ("year ended March 31, 2025\nBasis for Opinion", None),
    ("", None),
])
def test_only_a_plain_word_counts(text, ok):
    assert reports.opinion(text)["ok"] is ok


def test_reports_are_read_once_and_nothing_newer_is_replaced(monkeypatch):
    store, opened = MemoryStore(), []
    links = {"PDF": "https://x/a.pdf", "XML": "https://x/b.xml", "BROKEN": "https://x/c.pdf", "DOWN": "https://x/d.pdf", "NEWER": "https://x/e.pdf"}
    book.save(store, book.FILED, "NEWER", {"checks": {"auditor": {"ok": False, "as_of": "2027-03-31", "text": "x"}}, "seen": "s"})
    book.save(store, book.FILED, "PDF", {"checks": {"pledge": {"ok": True, "as_of": "2026-12-31", "text": "x"}}, "seen": "s"})
    monkeypatch.setattr(reports, "text_of", lambda raw: YEAR + "Basis for Opinion")

    def get(link):
        opened.append(link)
        if link == links["DOWN"]:
            raise nse_eod.NseError("timeout")
        return b"<broken" if link == links["BROKEN"] else results(end="2026-03-31", word="Declaration of unmodified opinion") if link == links["XML"] else b"pdf"
    monkeypatch.setattr(reports, "judge", lambda link, raw, real=reports.judge: 1 / 0 if raw == b"<broken" else real(link, raw))
    assert reports.read(store, get, links) == {"read": 3, "failed": ["BROKEN", "DOWN"]}
    got = book.by_symbol(store, book.FILED)
    assert got["PDF"]["checks"]["auditor"]["ok"] and got["PDF"]["checks"]["pledge"]["ok"] and got["PDF"]["seen"] == "s"
    assert got["XML"]["checks"]["auditor"]["ok"] and "ok" not in got["BROKEN"]["checks"]["auditor"]
    assert got["NEWER"]["checks"]["auditor"]["as_of"] == "2027-03-31" and links["NEWER"] not in opened
    opened.clear()
    assert reports.read(store, get, links)["read"] == 0 and opened == [links["DOWN"]]  # only what NSE didn't answer


def test_links_are_nse_files():
    assert all(x.startswith("https://nsearchives.nseindia.com/") for x in reports.LINKS.values())
    assert filings.facts(results(end="2026-03-31", word="Statement on impact of audit qualification"))["auditor"]["ok"] is False
