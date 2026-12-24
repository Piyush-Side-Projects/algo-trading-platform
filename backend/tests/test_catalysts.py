"""Company news of every scanned stock, and the one alert before the open."""
from datetime import datetime, timedelta, timezone

import pytest

from app.cloud.store import MemoryStore
from app.data import nse_eod
from app.growth import catalysts

IST = timezone(timedelta(hours=5, minutes=30))
FRIDAY, MONDAY = datetime(2026, 12, 18, 16, 25, tzinfo=IST), datetime(2026, 12, 21, 8, 55, tzinfo=IST)
LINK = "https://nsearchives.nseindia.com/corporate/{}_18122026161439_x.pdf"


@pytest.mark.parametrize("text, kind", [
    ("Acquisition. The Board approved the acquisition of 100% of Audeline Investments, S.L.", "deal"),
    ("Updates. Execution of a Share Purchase Agreement by a subsidiary", "deal"),
    ("Bagging/Receiving of orders/contracts. Received an order worth Rs. 120 crore", "order"),
    ("Scheme of Arrangement. Demerger of the chemicals business", "split"),
    ("Press Release. USFDA final approval for its tablets", "approval"),
    ("Disclosure under SEBI (Substantial Acquisition of Shares and Takeovers) Regulations, 2011", None),
    ("Acquisition of land at Pune for a new plant", None),
    ("Termination of the agreement for acquisition of XYZ", None),
    ("Show cause notice received from SEBI about the acquisition", None),
    ("Trading Window closure", None),
    ("Acquisition of 'to be incorporated companies'-XBRL. X Limited has informed the Exchange regarding Acquisition of to be incorporated companies", None),
    ("Update-Acquisition (including agreement to acquire)-XBRL. X Limited has informed the Exchange regarding Update-Acquisition", None),
    ("Acquisition. X Limited has informed the Exchange about completion of Acquisition", None),
    ("Updates. Acquisition of 25000 shares by Mr. A, Promoter & Director of the Company.", None),
    ("Scheme of Arrangement. Filing before the Hon'ble National Company Law Tribunal, Mumbai Bench.", None),
    ("General Updates. The Board of Directors of the Company in its meeting held on December 18, 2026 has approved the acquisition of Audeline Investments, S.L.", "deal"),
])
def test_which_filings_count(text, kind):
    assert catalysts.kind_of(text) == kind


def scan(store, **above):
    store.save_scan("2026-12-18", [{"symbol": s, "checks": [{"key": "trend", "ok": x, "text": ""}, {"key": "tradable", "ok": True, "text": ""}]} for s, x in above.items()], {})


def filing(symbol, text="The Board approved the acquisition of 100% of a company", at=FRIDAY.replace(minute=14), company="", subject="Acquisition"):
    return {"company": company, "link": LINK.format(symbol), "text": text, "subject": subject, "at": at.isoformat()}


def read(store, now, *items, load=dict):
    return catalysts.read(store, now, lambda _: list(items), load)


def test_a_friday_evening_deal_is_told_before_mondays_open():
    store = MemoryStore()
    scan(store, BELRISE=True, FALLING=False, EARLIER=True)
    items = [filing("BELRISE"), filing("FALLING"), filing("NOTSCANNED"), filing("EARLIER", at=FRIDAY.replace(hour=11))]
    assert read(store, FRIDAY, *items)["new"] == 3 and read(store, FRIDAY, *items)["new"] == 0
    assert not store.alerts()  # Friday evening: nothing can be bought yet
    assert read(store, MONDAY - timedelta(days=1))["alerted"] == []  # Sunday
    assert read(store, MONDAY)["alerted"] == ["BELRISE"]
    a, = store.alerts()
    assert (a["kind"], a["symbol"]) == ("catalyst", "BELRISE") and "Not a buy call" in a["body"] and a["link"] == LINK.format("BELRISE")
    assert read(store, MONDAY)["alerted"] == [] and len(store.alerts()) == 1


def test_one_alert_names_the_deals_first_then_the_largest_orders():
    store = MemoryStore()
    scan(store, A=True, B=True, C=True)
    order = lambda s, n: filing(s, f"Received an order worth Rs. {n} crore", subject="Bagging/Receiving of orders/contracts")
    read(store, FRIDAY, order("A", 50), order("B", 900), filing("C"))
    assert read(store, MONDAY)["alerted"] == ["C", "B", "A"]
    assert "B: new order, ₹900 crore." in store.alerts()[0]["body"]


def test_the_company_name_finds_a_stock_whose_link_does_not():
    store = MemoryStore()
    scan(store, BELRISE=True)
    item = {**filing("x"), "link": "https://nsearchives.nseindia.com/corporate/1.pdf", "company": "Belrise Industries Limited"}
    assert read(store, FRIDAY, item, load=lambda: {"BELRISE": {"name": "Belrise Industries Limited"}})["new"] == 1


def test_a_feed_that_is_down_does_not_hold_back_the_alert():
    store = MemoryStore()
    scan(store, BELRISE=True)
    read(store, FRIDAY, filing("BELRISE"))

    def down(_):
        raise nse_eod.NseError("403")
    out = catalysts.read(store, MONDAY, down, dict)
    assert out["alerted"] == ["BELRISE"] and out["note"].startswith("not read")
