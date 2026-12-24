"""The checks read from NSE's XBRL files (app/growth/filings.py), on made-up files with the element names of the real ones."""
import pytest

from app.cloud.store import MemoryStore
from app.data import nse_eod
from app.growth import book, filings

FORM = 'xmlns:x="http://www.xbrl.org/2003/instance" xmlns:d="http://xbrl.org/2006/xbrldi" xmlns:c="http://www.sebi.gov.in/xbrl/in-capmkt"'


def results(end="2026-09-30", start="2026-04-01", sales=1000, word="Not applicable", deals=(), has="true"):
    ctx = lambda i, s, extra="": f'<x:context id="{i}"><x:entity><x:identifier>1</x:identifier></x:entity><x:period><x:startDate>{s}</x:startDate><x:endDate>{end}</x:endDate></x:period>{extra}</x:context>'
    out = [ctx("OneD", "2026-07-01"), ctx("FourD", start), f'<c:DateOfEndOfReportingPeriod contextRef="OneD">{end}</c:DateOfEndOfReportingPeriod>',
           f'<c:RevenueFromOperations contextRef="OneD">{sales / 2}</c:RevenueFromOperations>', f'<c:RevenueFromOperations contextRef="FourD">{sales}</c:RevenueFromOperations>',
           f'<c:{filings.OPINION} contextRef="OneD">{word}</c:{filings.OPINION}>', f'<c:{filings.HAS_DEALS} contextRef="OneD">{has}</c:{filings.HAS_DEALS}>' if has else ""]
    for n, (who, tie, kind, amount) in enumerate(deals):
        i = f"D{n}"
        out += [ctx(i, "2026-07-01", '<x:scenario><d:typedMember dimension="c:RelatedPartyTransactionAxis"><c:RelatedPartyTransactionDomain>1</c:RelatedPartyTransactionDomain></d:typedMember></x:scenario>'),
                f'<c:NameOfCounterParty contextRef="{i}">{who}</c:NameOfCounterParty>',
                f'<c:RelationshipOfTheCounterpartyWithTheListedEntityOrItsSubsidiary contextRef="{i}">{tie}</c:RelationshipOfTheCounterpartyWithTheListedEntityOrItsSubsidiary>',
                f'<c:TypeOfRelatedPartyTransaction contextRef="{i}">{kind}</c:TypeOfRelatedPartyTransaction>',
                f'<c:AmountOfRelatedPartyTransactionDuringTheReportingPeriod contextRef="{i}">{amount}</c:AmountOfRelatedPartyTransactionDuringTheReportingPeriod>']
    return f"<x:xbrl {FORM}>{''.join(out)}</x:xbrl>".encode()


def shares(pledged="false", day="2026-12-31"):
    return (f'<x:xbrl {FORM}><c:DateOfReport contextRef="MainI">{day}</c:DateOfReport><c:{filings.PLEDGED}UnderPledged contextRef="MainI">{pledged}</c:{filings.PLEDGED}UnderPledged>'
            f'<c:{filings.PLEDGED}UnderNonDisposalUndertaking contextRef="MainI">false</c:{filings.PLEDGED}UnderNonDisposalUndertaking></x:xbrl>').encode()


def test_pledges():
    assert filings.facts(shares()) == {"pledge": {"ok": True, "as_of": "2026-12-31", "text": "Promoters had no shares pledged or locked on 31 Dec 2026"}}
    assert filings.facts(shares("true"))["pledge"]["ok"] is False


def test_the_auditors_word_counts_only_on_yearly_accounts():
    assert "auditor" not in filings.facts(results())
    year = dict(end="2027-03-31", start="2026-04-01")
    assert filings.facts(results(**year, word="Declaration of unmodified opinion"))["auditor"]["ok"] is True
    assert filings.facts(results(**year, word="Statement on impact of audit qualification"))["auditor"]["ok"] is False


@pytest.mark.parametrize("deals, ok, said", [
    ([("A LTD", "Promoter group company", "Purchase of goods", 60), ("B LTD", "Fellow subsidiary", "Sale of goods", -30)], True, "9% of sales"),
    ([("A LTD", "Promoter group company", "Purchase of goods", 60), ("B LTD", "Fellow subsidiary", "Sale of goods", -80)], False, "14% of sales in the half year to 30 Sep 2026, most with B Ltd"),
    ([("OWN LTD", "Wholly owned subsidiary", "Loan", 900), ("X", "Managing Director", "Remuneration", 300), ("PF TRUST", "Benefit plan", "Contribution for employee provident fund", 200)], True, "0% of sales"),  # its own firm, and pay
    ([("A LTD", "Promoter", "Loan", 9e9)], None, "can't be right"),
])
def test_deals_with_the_promoters_other_firms(deals, ok, said):
    got = filings.facts(results(deals=deals))["related"]
    assert got["ok"] is ok and said in got["text"]


def test_deals_of_a_year_end_file_are_set_against_half_the_years_sales():
    got = filings.facts(results(end="2027-03-31", sales=2000, deals=[("A", "Promoter", "Sale of goods", 150)]))["related"]
    assert got["ok"] is False and "15% of sales" in got["text"]


def test_no_deals_and_nothing_said():
    assert filings.facts(results(has="false"))["related"]["ok"] is True
    assert "related" not in filings.facts(results(has=""))


def item(n, company="Tinna Rubber And Infrastructure Limited", day="2027-01-10"):
    return {"company": company, "link": f"{filings.FROM}F_{n}.xml", "at": f"{day}T10:0{n}:00+05:30", "text": "", "subject": ""}


def test_files_are_kept_for_every_company_and_read_once_for_the_list():
    store, opened = MemoryStore(), []
    book.listed(store)
    book.change(store, "TINNARUBR", hand=["debt", "pledge"])
    feeds = {"results": [item(1), item(2, "Newcomer Limited"), {**item(3), "link": "https://example.com/x.xml"}], "shares": [item(4)]}
    assert filings.collect(store, feeds.get) == {"results": {"files": 2, "new": 2}, "shares": {"files": 1, "new": 1}}
    assert filings.collect(store, feeds.get)["results"]["new"] == 0
    files = {"F_1.xml": results(), "F_4.xml": shares("true"), "F_2.xml": shares()}

    def get(link):
        opened.append(link.rpartition("/")[2])
        return files[opened[-1]]
    assert filings.read(store, get)["changed"] == ["TINNARUBR pledge"] and opened == ["F_1.xml", "F_4.xml"]
    assert filings.read(store, get)["read"] == 0
    assert book.get(store, "TINNARUBR")["hand"] == ["debt"]  # the tick was older than the pledge
    alert = next(a for a in store.alerts() if a["symbol"] == "TINNARUBR")
    assert alert["kind"] == "growth_review" and "pledged" in alert["body"]
    book.add(store, "NEWCO", by="screen", name="Newcomer Limited")  # found later: its file is there already
    assert filings.read(store, get)["read"] == 1 and book.by_symbol(store, book.FILED)["NEWCO"]["checks"]["pledge"]["ok"]
    # a correction of an older quarter doesn't replace the newer answer; a file that can't be read is passed over
    filings.collect(store, {"results": [], "shares": [item(5, day="2027-01-12"), item(6, day="2027-01-13")]}.get)
    files |= {"F_5.xml": b"<broken", "F_6.xml": shares("false", "2026-09-30")}
    assert filings.read(store, get)["failed"] == ["TINNARUBR"]
    assert book.by_symbol(store, book.FILED)["TINNARUBR"]["checks"]["pledge"]["ok"] is False


def test_nse_not_answering_waits_for_the_next_run():
    store = MemoryStore()
    filings.collect(store, {"results": [], "shares": [item(1)]}.get)

    def down(link):
        raise nse_eod.NseError("timeout")
    assert filings.read(store, down)["read"] == 0 and filings.read(store, lambda link: shares())["read"] == 1


def test_a_filing_can_tick_a_check():
    rest = {"hand": [k for k, _, _ in book.HAND_CHECKS if k != "pledge"]}
    said = lambda ok: {"checks": {"pledge": {"ok": ok}}}
    assert not book.checked(rest) and book.checked(rest, said(True)) and not book.checked(rest, said(False))
    assert book.checked({"hand": [*rest["hand"], "pledge"]}, said(False))  # he read it and accepts it


def test_the_first_four_start_with_what_their_filings_said():
    store = MemoryStore()
    book.add(store, "EMMVEE", by="screen", name="Emmvee Photovoltaic Power Limited")
    book.listed(store)
    for sym in ("SANDUMA", "BHARATSE", "TINNARUBR"):
        book.get(store, sym) or book.add(store, sym, by="you", name=sym)
    filings.read(store, lambda link: b"")
    got = book.by_symbol(store, book.FILED)
    assert set(got) == {"SANDUMA", "BHARATSE", "EMMVEE", "TINNARUBR"} and not store.alerts()
    assert "ok" not in got["BHARATSE"]["checks"]["auditor"] and all(c["link"].startswith("https://nsearchives") for r in got.values() for c in r["checks"].values())


def test_the_list_opens_with_an_open_answer():
    from fastapi.testclient import TestClient

    from app.cloud.store import get_store
    from app.main import app

    store = MemoryStore()
    book.listed(store)
    filings.read(store, lambda link: b"")
    app.dependency_overrides[get_store] = lambda: store
    try:
        r = TestClient(app).get("/api/multibagger")
    finally:
        app.dependency_overrides.pop(get_store)
    row = next(x for x in r.json()["rows"] if x["symbol"] == "BHARATSE")
    assert r.status_code == 200 and row["checked"] is False and "income tax search" in row["filed"]["auditor"]["text"]
