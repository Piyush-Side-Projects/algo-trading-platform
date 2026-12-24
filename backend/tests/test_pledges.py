"""Promoter pledges from public stock pages (app/picks/pledges.py). The page snippets are cut from the real pages of 24 Dec 2026."""
import urllib.error
from datetime import date, datetime, timedelta, timezone
from io import BytesIO

import pytest

from app.cloud.store import MemoryStore
from app.growth import book
from app.picks import company, pledges
from app.picks.pledges import Blocked, Failed

NOW = datetime(2026, 12, 25, 4, 0, tzinfo=timezone.utc)
FIN = "https://ticker.finology.in/company/"
TL = "https://trendlyne.com/equity/"
MW = "https://www.moneyworks4me.com/share-price/"


def fin(pledged="0.00", quarter="Sep 2026", held="29.04"):
    return f"""title='Based on Promoter Pledging %'><h4>Promoter Pledging %</h4> <table class="t"><thead><tr><th scope="col">Date</th><th scope="col">Promoter %</th>
      <th scope="col">Pledge %</th></tr></thead><tbody><tr> <td>{quarter}</td> <td class="x">{held}</td><td>{pledged}</td></tr><tr><td>Jun 2026</td><td>29.21</td><td>7.00</td></tr></tbody></table>"""


def tl(pledged="0.00", quarter="Sep 2026"):
    q = "&quot;"
    return (f'<div data-promoterBarChart="[[{q}Quarter{q}, {q}Promoter Holding (%){q}, {{{q}role{q}: {q}annotation{q}}}, {q}Pledges as % of promoter shares (%){q}, {{{q}role{q}: {q}annotation{q}}}], '
            f'[{q}{quarter}{q}, 74.03, {q}74.03 %{q}, {pledged}, {q}{pledged} %{q}], [{q}Jun 2026{q}, 74.0, {q}{q}, 9.0, {q}{q}]]"></div>')


def mw(pledged="0.00"):
    return f"<li>Promoters <b>(74.14%)</b></li><p>Pledged shares as % of Promoter&#39;s holding (%) <span>({pledged}%)</span></p>"


class Web:
    """What each site gives for any stock: a text, or an error."""

    def __init__(self, finology=None, trendlyne=None, moneyworks=None):
        self.sites, self.asked = {FIN: finology, TL: trendlyne, MW: moneyworks}, []

    def __call__(self, url):
        self.asked.append(url)
        said = next(v for k, v in self.sites.items() if url.startswith(k))
        if isinstance(said, Exception):
            raise said
        if url.endswith("/stock-page/"):
            return TL + f"969/{url.split('/')[4]}/omaxe-ltd/", "a page without the figure"
        return url, said or "<title>Nothing here</title>"


def ask(web, rest=None, symbol="OMAXE"):
    return pledges.ask(symbol, "Omaxe Limited", NOW, {} if rest is None else rest, web)


def test_the_first_site_is_believed_and_no_other_is_asked():
    web = Web(finology=fin())
    got = ask(web)
    assert got["ok"] is True and got["as_of"] == "2026-09-30" and got["text"] == "Promoters had no shares pledged in Sep 2026, says Finology"
    assert web.asked == [FIN + "OMAXE"] == [got["link"]]


def test_backups_in_turn():
    got = ask(Web(finology=Failed("timeout"), trendlyne=tl("9.32")))
    assert got["ok"] is False and got["text"] == "Promoters had 9.32% of their shares pledged in Sep 2026, says Trendlyne"
    assert got["link"] == TL + "share-holding/969/OMAXE/latest/omaxe-ltd/"
    web = Web(finology=Blocked("403"), trendlyne=Failed("500"), moneyworks=mw())
    got = ask(web)
    assert got["ok"] is True and "MoneyWorks4me, which gives no date" in got["text"] and web.asked[-1] == MW + "OMAXE/omaxe-ltd"


@pytest.mark.parametrize("page", [
    fin(quarter="Jun 2026"),  # an older quarter than every company has filed
    fin(held="0.00"), fin(pledged="101"), "<h4>Promoter Pledging %</h4><table></table>", "<h4>Promoter Pledging %</h4>", "",
])
def test_what_cannot_be_trusted_is_a_failure_never_a_pass(page):
    assert ask(Web(finology=page)) == {"read": NOW.isoformat(), "tried": [{"site": s, "state": "failed"} for s in pledges.SITES]}


def test_a_page_of_another_company_is_not_read():
    def page(url):
        return ("https://trendlyne.com/equity/1/OTHER/other-ltd/" if url.startswith(TL) else "https://www.moneyworks4me.com/find-best-stocks/"), fin("x") + tl() + mw()
    assert "ok" not in ask(page)


def test_a_wall_counts_as_blocked_and_is_left_alone_for_a_day():
    rest = {}
    got = ask(Web(finology="<title>Attention Required! | Cloudflare</title>"), rest)
    assert [t["state"] for t in got["tried"]] == ["blocked", "failed", "failed"] and set(rest) == {"Finology"}
    web = Web(finology=fin(), moneyworks=mw())
    assert ask(web, rest)["ok"] is True and not any(u.startswith(FIN) for u in web.asked)
    assert datetime.fromisoformat(rest["Finology"]) == NOW + timedelta(days=1)


@pytest.mark.parametrize("error, kind", [
    (urllib.error.HTTPError("u", 403, "no", {}, BytesIO(b"")), Blocked), (urllib.error.HTTPError("u", 429, "slow", {}, BytesIO(b"")), Blocked),
    (urllib.error.HTTPError("u", 503, "x", {}, BytesIO(b"<title>Just a moment...</title>")), Blocked),
    (urllib.error.HTTPError("u", 404, "x", {}, BytesIO(b"")), Failed), (TimeoutError("slow"), Failed), (urllib.error.URLError("dns"), Failed),
])
def test_blocked_or_failed(monkeypatch, error, kind):
    def stop(*a, **k):
        raise error
    monkeypatch.setattr(pledges, "PAUSE", 0)
    monkeypatch.setattr(pledges.urllib.request, "urlopen", stop)
    with pytest.raises(kind):
        pledges.fetch(FIN + "OMAXE")


@pytest.mark.parametrize("day, due", [("2026-12-25", "2026-09-30"), ("2027-01-20", "2026-09-30"), ("2027-01-22", "2026-12-31"), ("2027-05-01", "2027-03-31")])
def test_the_quarter_every_company_has_filed(day, due):
    assert pledges.quarter_due(date.fromisoformat(day)).isoformat() == due


def scan(*symbols):
    s = MemoryStore()
    s.save_scan("2026-12-24", [{"symbol": x, "isin": f"I{x}", "name": f"{x} Limited", "pick": {"strong": x.startswith("S")}} for x in symbols] + [{"symbol": "HELD", "list": "own"}], {})
    return s


def pledge(store, symbol):
    return next(c for c in company.Answers(store).checks(symbol) if c["key"] == "pledge")


def test_a_few_a_run_strongest_first_and_only_what_no_filing_answers():
    s, web = scan("A", "B", "C", "D", "E", "S1", "FILED"), Web(finology=fin())
    book.save(s, book.FILED, "FILED", {"checks": {"pledge": {"ok": False, "as_of": "2026-09-30", "text": "filed"}}})
    assert pledges.refresh(s, NOW, web) == {"read": 4, "failed": [], "left": 2}
    assert [u.removeprefix(FIN) for u in web.asked] == ["S1", "A", "B", "C"]
    assert pledges.refresh(s, NOW, web)["left"] == 0 and pledges.refresh(s, NOW, web)["read"] == 0
    assert pledge(s, "A")["ok"] is True and pledge(s, "FILED")["text"] == "filed" and pledge(s, "HELD")["ok"] is None
    assert pledges.refresh(s, NOW + timedelta(days=30), Web(finology=fin(quarter="Dec 2026")))["read"] == 4  # again, for the newer quarter
    assert pledges.refresh(scan("A"), NOW, web, seconds_left=lambda: 30)["read"] == 0


def test_the_panel_gets_each_site_and_the_check_stays_open():
    s = scan("A")
    assert pledges.refresh(s, NOW, Web(finology=Blocked("403"))) == {"read": 0, "failed": ["A"], "left": 0, "blocked_by": ["Finology"]}
    c = pledge(s, "A")
    assert c["ok"] is None and c["sites"] == [{"site": "Finology", "state": "blocked"}, {"site": "Trendlyne", "state": "failed"}, {"site": "MoneyWorks4me", "state": "failed"}]
    web = Web(finology=fin())
    assert pledges.refresh(s, NOW + timedelta(hours=11), web)["left"] == 0 and not web.asked
    company.tick(s, "A", "pledge", True)
    assert pledge(s, "A")["ok"] is True and "sites" not in pledge(s, "A")
    assert pledges.refresh(s, NOW + timedelta(hours=25), web)["read"] == 1 and pledge(s, "A").get("by") is None


def test_a_filing_and_nse_win_and_an_older_answer_survives_a_failure():
    s = scan("A")
    pledges.refresh(s, NOW, Web(finology=fin()))
    later = NOW + timedelta(days=31)
    assert pledges.refresh(s, later, Web())["failed"] == ["A"] and pledge(s, "A")["ok"] is True and "Sep 2026" in pledge(s, "A")["text"]
    book.save(s, book.FILED, "A", {"checks": {"pledge": {"ok": False, "as_of": "2026-12-31", "text": "filed"}}})
    assert pledge(s, "A")["text"] == "filed" and pledges.refresh(s, later + timedelta(days=1), Web())["left"] == 0
    s2 = scan("A")
    pledges.refresh(s2, NOW, Web(finology=fin()))
    company.save_pledged(s2, {"A"}, "2026-12-24")
    assert pledge(s2, "A")["ok"] is False
