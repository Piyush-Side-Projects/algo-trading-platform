"""The backtest job (weekday evenings after the scan): works out what the app would have said about every Nifty 500
stock on each past evening, for the Test tab.

The first run covers two years of evenings for about 500 stocks; the job stops before the Lambda limit, saves, and the
next run goes on ("partial": true). The last year is done first for every stock, and the Test tab opens once that is
complete. After that each evening adds one day. When a rule or filter in the code changes, everything is worked out again
in the background while the tab keeps showing the previous result.
"""
from __future__ import annotations

import logging
import time
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone

from app.backtest import signals
from app.backtest.rules import RULES
from app.backtest.store import BundleStore
from app.cloud.candles import CandleStore
from app.cloud.store import Store
from app.data import nse_eod
from app.report.report import NIFTY

log = logging.getLogger(__name__)
IST = timezone(timedelta(hours=5, minutes=30))
INDICES = {
    "nifty50": "https://nsearchives.nseindia.com/content/indices/ind_nifty50list.csv",
    "nifty250": "https://nsearchives.nseindia.com/content/indices/ind_niftylargemidcap250list.csv",  # Nifty LargeMidcap 250
    "nifty500": nse_eod.INDEX_LIST_URLS["nifty500"],
}
REFRESH_DAYS = 7
FIRST_PASS_DAYS = 380  # a year of evenings and a few before it, so a 1 year test starts with its orders in place
SAVE_RESERVE_S = 45


def load_indices(store: Store, today: date, fetch: Callable[[str], list[dict]], notes: dict[str, str]) -> dict[str, list[dict]]:
    """Members of each index, re-read weekly; the last list is kept when NSE can't be reached."""
    out = {}
    for name, url in INDICES.items():
        old = store.get("INDEX", name)
        if old and (today - date.fromisoformat(old["refreshed"])).days < REFRESH_DAYS:
            out[name] = old["members"]
            continue
        try:
            rows = [{"symbol": r["symbol"], "isin": r["isin"]} for r in fetch(url)]
            store.put({"pk": "INDEX", "sk": name, "refreshed": today.isoformat(), "members": rows})
            out[name] = rows
        except (nse_eod.NseError, OSError) as e:
            notes[name] = f"not read: {e}"
            if old:
                out[name] = old["members"]
    return out


def _pass(stocks: dict[str, dict], members: dict[str, str], candles: CandleStore, since: date, new_bars: bool,
          stop: Callable[[], bool], notes: dict[str, str]) -> bool:
    """Work out every missing day from `since` on, for every stock. False when time ran out."""
    for isin, sym in members.items():
        if stop():
            return False
        e = stocks.get(isin)
        if not new_bars and (e is None or {d for d in e["days"] if d >= since.isoformat()} <= set(e["done"])):
            continue
        daily = candles.load(isin, "1d")
        if not daily:
            continue
        try:
            stocks[isin] = e = signals.refresh_bars(e if e and e["symbol"] == sym else signals.blank(sym), daily)
            if not signals.fill(e, daily, since, stop):
                return False
        except Exception:  # one bad series must not stop the others; it is left out of tests
            log.exception("backtest signals failed for %s", sym)
            notes[sym] = "could not be read"
            stocks.pop(isin, None)
    return True


def run(store: Store, candles: CandleStore, bundles: BundleStore, today: date | None = None, deadline: float | None = None,
        fetch: Callable[[str], list[dict]] = nse_eod.fetch_index_list) -> dict:
    """deadline: time.monotonic() value at which the function would be cut off."""
    today = today or datetime.now(IST).date()
    notes: dict[str, str] = {}
    indices = load_indices(store, today, fetch, notes)
    members = {m["isin"]: m["symbol"] for rows in indices.values() for m in rows}
    if not members:
        return {"error": "no index list yet", "notes": notes}
    version = signals.version()
    ready = bundles.load("ready")
    if ready and ready["version"] == version:
        name, bundle = "ready", ready
    else:
        name, bundle = "building", bundles.load("building")
        if not bundle or bundle["version"] != version:
            bundle = {"version": version, "stocks": {}}
    stop = (lambda: time.monotonic() > deadline - SAVE_RESERVE_S) if deadline else (lambda: False)

    stocks: dict[str, dict] = bundle["stocks"]
    first = complete = False
    # One stock's candles at a time: holding all of them would not fit in the Lambda's memory.
    for days_back in (FIRST_PASS_DAYS, signals.KEEP_DAYS):
        complete = _pass(stocks, members, candles, today - timedelta(days=days_back), days_back == FIRST_PASS_DAYS, stop, notes)
        if days_back == FIRST_PASS_DAYS:
            first = complete
        if not complete:
            break
    year = (today - timedelta(days=FIRST_PASS_DAYS)).isoformat()
    ready_n = sum(1 for e in stocks.values() if e["done"] and set(d for d in e["days"] if d >= year) <= set(e["done"]))
    bundle.update(indices={k: [m["isin"] for m in v] for k, v in indices.items()}, as_of=today.isoformat(), stocks_ready=ready_n,
                  stocks_total=len(members), nifty={signals.ist_day(c).isoformat(): c.close for c in candles.load(NIFTY, "1d")})
    if name == "building" and first and stocks:
        bundles.save("ready", bundle)
        bundles.save("building", {"version": "", "stocks": {}})
    else:
        bundles.save(name, bundle)
    calls = {r.key: sum(len({s[5] for s in signals.view(e, r.key)["signals"].values()}) for e in stocks.values()) for r in RULES}
    return {"as_of": today.isoformat(), "partial": not complete, "stocks_ready": ready_n, "stocks_total": len(members),
            "no_candles": len(members) - len(stocks), "setups_with_a_call": calls["now"],
            "calls_by_rules": calls, "notes": notes}
