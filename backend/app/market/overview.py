"""The Dashboard tab: what the whole market is doing, from closing prices only. It never changes a call.

- breadth: how many index stocks are above their 50-day and 200-day averages, how many rose and fell, how many closed at a
  1-year high or low;
- volatility: India VIX;
- how the main and sector indexes moved.

The evening Lambda builds it after the scan's alerts are out (lambda_handler.evening), so nothing here can hold up a call. It is
stored as one bundle beside the test's (backtest/store.py). Index closes come from NSE's file of all indices, one file a day, each
read once; days that could not be read are asked for again the next evening.
"""
from __future__ import annotations

import logging
import time
from collections import defaultdict
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import date

from app.backtest.signals import ist_day
from app.backtest.store import BundleStore
from app.backtest.strong import average
from app.cloud.candles import CandleStore
from app.data import nse_eod

log = logging.getLogger(__name__)
BUNDLE = "overview"
CLOSES = "overview-indexes"  # every day read so far: {"names", "days", "closes": key -> day -> close}
SESSIONS = 251  # a year of moves and the close before it
YEAR = 250  # sessions a 1-year high or low looks back
HALF = 0.5  # a day counts as a session when this share of the stocks traded; stocks listed during the year have no price before
COVERAGE = 0.9  # the newest day needs this share, or it waits for the prices that are missing
WORKERS, GIVE_UP = 8, 3
VIX = "vix"
VIX_UPSTOX = "NSE_INDEX|India VIX"
# key, name in the app, name in NSE's file, group
INDEXES = [
    ("nifty50", "Nifty 50", "Nifty 50", "main"), ("next50", "Nifty Next 50", "Nifty Next 50", "main"),
    ("midcap150", "Nifty Midcap 150", "Nifty Midcap 150", "main"), ("smallcap250", "Nifty Smallcap 250", "Nifty Smallcap 250", "main"),
    ("nifty500", "Nifty 500", "Nifty 500", "main"), ("bank", "Nifty Bank", "Nifty Bank", "main"),
    ("auto", "Auto", "Nifty Auto", "sector"), ("finance", "Financial services", "Nifty Financial Services", "sector"),
    ("fmcg", "FMCG", "Nifty FMCG", "sector"), ("health", "Healthcare", "Nifty Healthcare Index", "sector"),
    ("it", "IT", "Nifty IT", "sector"), ("media", "Media", "Nifty Media", "sector"), ("metal", "Metal", "Nifty Metal", "sector"),
    ("pharma", "Pharma", "Nifty Pharma", "sector"), ("privatebank", "Private banks", "Nifty Private Bank", "sector"),
    ("psubank", "PSU banks", "Nifty PSU Bank", "sector"), ("realty", "Realty", "Nifty Realty", "sector"),
    ("durables", "Consumer durables", "Nifty Consumer Durables", "sector"), ("oilgas", "Oil and gas", "Nifty Oil & Gas", "sector"),
    ("energy", "Energy", "Nifty Energy", "sector"), ("infra", "Infrastructure", "Nifty Infrastructure", "sector"),
]
NAMES = {VIX: nse_eod.index_key("India VIX")} | {key: nse_eod.index_key(name) for key, _, name, _ in INDEXES}


# ---------- breadth ----------

def breadth(stocks: Iterable[tuple[list[str], list[float]]]) -> tuple[list[str], dict[str, list]]:
    """`stocks`: (days, closes) of each stock, oldest first. (the last SESSIONS sessions, one value a session for each count)."""
    count: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    total = 0
    for days, closes in stocks:
        if not days:
            continue
        total += 1
        a50, a200 = average(closes, 50), average(closes, 200)
        for i, d in enumerate(days):
            n, c = count[d], closes[i]
            n["traded"] += 1
            for name, a in (("50", a50[i]), ("200", a200[i])):
                if a is not None:
                    n["has" + name] += 1
                    n["above" + name] += c > a
            if i:
                n["up"] += c > closes[i - 1]
                n["down"] += c < closes[i - 1]
            if i >= YEAR - 1 and i >= len(days) - SESSIONS:
                before = closes[i - YEAR + 1:i]
                n["year"] += 1
                n["highs"] += c > max(before)
                n["lows"] += c < min(before)
    days = sorted(d for d, n in count.items() if n["traded"] >= HALF * total)
    while days and count[days[-1]]["traded"] < COVERAGE * total:
        days.pop()
    days = days[-SESSIONS:]
    rows = [count[d] for d in days]
    share = lambda n, name: round(100 * n["above" + name] / n["has" + name], 1) if n["has" + name] else None
    return days, {"above50": [share(n, "50") for n in rows], "above200": [share(n, "200") for n in rows],
                  "up": [n["up"] for n in rows], "down": [n["down"] for n in rows],
                  "highs": [n["highs"] if n["year"] else None for n in rows], "lows": [n["lows"] if n["year"] else None for n in rows]}


def market_state(nifty: list[float | None], above200: float | None) -> dict | None:
    """Strong, choppy or weak, by the same two facts as the strategy test (backtest/regimes.py): the Nifty 50 over its 50-day
    average, and at least half of the stocks over their 200-day average."""
    last = [c for c in nifty[-50:] if c is not None]
    if len(last) < 50 or above200 is None:
        return None
    rising, broad = last[-1] > sum(last) / 50, above200 >= 50
    return {"kind": ("weak", "choppy", "strong")[rising + broad], "nifty_above_50": rising, "above200": above200}


# ---------- indexes ----------

def read_closes(bundles: BundleStore, sessions: list[str], fetch: Callable[[date], dict[str, float]], vix: Callable[[], list] | None = None,
                deadline: float | None = None) -> tuple[dict[str, dict[str, float]], str]:
    """(key -> day -> close, a note for the job's log). vix: India VIX candles from elsewhere, for days NSE's file doesn't have it."""
    old = bundles.load(CLOSES, fresh=True) or {}
    if old.get("names") != NAMES:
        old = {"days": [], "closes": {}}
    closes = {key: {d: x for d, x in old["closes"].get(key, {}).items() if d >= sessions[0]} for key in NAMES}
    have, failed = {d for d in old["days"] if d >= sessions[0]}, []

    def one(d: str) -> tuple[str, dict[str, float] | None]:
        if len(failed) >= GIVE_UP or deadline and time.monotonic() > deadline:
            return d, None
        try:
            return d, fetch(date.fromisoformat(d))
        except nse_eod.NotPublished:  # every day here is one the stocks traded on: the file is late, not absent
            return d, None
        except Exception as e:
            failed.append(str(e)[:120])
            return d, None

    with ThreadPoolExecutor(WORKERS) as pool:
        for d, got in pool.map(one, [d for d in reversed(sessions) if d not in have]):
            if got:
                have.add(d)
                for key, name in NAMES.items():
                    if name in got:
                        closes[key][d] = got[name]
    if vix and any(d not in closes[VIX] for d in sessions):
        try:
            closes[VIX] = {d: c.close for c in vix() if (d := ist_day(c).isoformat()) >= sessions[0]} | closes[VIX]
        except Exception as e:
            failed.append(f"India VIX: {e}"[:120])
    bundles.save(CLOSES, {"names": NAMES, "days": sorted(have), "closes": closes})
    missing = [key for key in NAMES if not closes[key]]
    return closes, (f"{len(have)} of {len(sessions)} days, VIX {len(closes[VIX])}" + (f", no closes for {', '.join(missing)}" if missing else "")
                    + (f", failed: {failed[0]}" if failed else ""))


# ---------- the evening ----------

def run(isins: list[str], candles: CandleStore, bundles: BundleStore, fetch: Callable[[date], dict[str, float]] = nse_eod.fetch_index_closes,
        vix: Callable[[], list] | None = None, deadline: float | None = None) -> dict:
    """Works the overview out and stores it. Returns a short summary for the log."""
    def load(isin: str) -> tuple[list[str], list[float]]:
        if deadline and time.monotonic() > deadline:
            raise TimeoutError("no time left to read the prices")
        bars = candles.load(isin, "1d")
        return [ist_day(c).isoformat() for c in bars], [c.close for c in bars]

    with ThreadPoolExecutor(WORKERS) as pool:
        stocks = [s for s in pool.map(load, isins) if s[0]]
    days, counts = breadth(stocks)
    if not days:
        return {"skipped": "no prices yet"}
    closes, note = read_closes(bundles, days, fetch, vix, deadline)
    line = lambda key: [closes[key].get(d) for d in days]
    out = {"as_of": days[-1], "stocks": len(stocks), "days": days, "breadth": counts, "vix": line(VIX),
           "indexes": [{"key": key, "label": label, "group": group, "closes": line(key)} for key, label, _, group in INDEXES if closes[key]],
           "state": market_state(line("nifty50"), counts["above200"][-1])}
    bundles.save(BUNDLE, out)
    return {"as_of": days[-1], "stocks": len(stocks), "sessions": len(days), "state": (out["state"] or {}).get("kind"), "index_files": note}
