"""The search for new companies: every normal NSE stock with enough trading, every Saturday, on the figures in figures.py. Results
come out over six weeks each quarter, so a weekly search meets them within days. It takes a few runs of the job (news.py runs beside it every 30 minutes), because Upstox allows
2,000 requests in 30 minutes and the evening scan needs some of them. What is left is stored and the next run goes on.

Companies on the list are read again when their results are filed (news.py puts them in DUE) and once a week. New results that turned
weak move a stock off the list (figures.weakened), unless it is held: then it stays and he is told."""
from __future__ import annotations

import logging
import time
from collections.abc import Callable
from datetime import date, datetime, time as clock, timedelta, timezone
from statistics import median
from urllib.parse import quote

from app.cloud.store import Store, now_iso
from app.data import nse_eod, upstox
from app.growth import book
from app.growth.figures import Company, Get, stalled, weakened
from app.market_calendar import is_trading_day

log = logging.getLogger(__name__)
IST = timezone(timedelta(hours=5, minutes=30))
SEARCH_DAY = 5  # Saturday: no market, no evening scan, a week's results are in
MIN_TURNOVER = 1e7  # ₹1 crore a day, the middle of the last 5 sessions
REQUESTS = 600  # to Upstox in one run
IN_A_ROW = 15  # failures: Upstox is down, stop and go on next time
READING = 3  # raise it when figures.py reads differently: what was read before is read again
READ_AGAIN = 7  # days: a filing can be missed on a busy day
FIRST_QUARTER = "2026-09-01"  # the last quarter when the first stocks were dropped
DUE_DAYS = 12  # how long to wait for filed results to show up at Upstox
EVENING = (18, 20)  # IST hours left to the evening scan
MARKET = (clock(9, 0), clock(15, 45))  # and on trading days while live prices are read


class Stop(Exception):
    """No requests or time left in this run, or Upstox doesn't answer."""


def season(today: date) -> date:
    """The latest search day on or before `today`."""
    return today - timedelta(days=(today.weekday() - SEARCH_DAY) % 7)


class Screen:
    def __init__(self, store: Store, now: datetime, get: Get = upstox.fundamentals, bhavcopy: Callable = nse_eod.fetch_bhavcopy,
                 deadline: float | None = None, requests: int = REQUESTS) -> None:
        self.store, self.now, self._get, self.bhavcopy = store, now.astimezone(IST), get, bhavcopy
        self.deadline, self.left, self.fails = deadline, requests, 0

    def get(self, *a, **kw):
        if self.left <= 0 or self.deadline is not None and time.monotonic() > self.deadline:
            raise Stop("continues in the next run")
        self.left -= 1
        try:
            out = self._get(*a, **kw)
        except upstox.UpstoxError as e:
            self.fails += 1
            if any(c in str(e) for c in ("Error 401", "Error 403", "Error 429")) or self.fails >= IN_A_ROW:
                raise Stop(f"Upstox: {e}") from e
            raise
        self.fails = 0
        return out

    def _recent(self, days: int) -> list[dict]:
        """The last daily price files, newest first."""
        out = []
        for back in range(12):
            try:
                out.append(self.bhavcopy(self.now.date() - timedelta(days=back)))
            except (nse_eod.NseError, OSError):
                continue
            if len(out) == days:
                break
        return out

    def _queue(self) -> list[list]:
        """[symbol, ISIN, price] of every stock to read. Company shares only: a fund's ISIN starts with INF."""
        files = self._recent(5)
        if not files:
            raise Stop("no NSE price file could be read")
        out = []
        for sym, r in files[0].items():
            traded = [f[sym].turnover for f in files if sym in f]
            if r.series == "EQ" and r.isin.startswith("INE") and median(traded) >= MIN_TURNOVER:
                out.append([sym, r.isin, r.candle.close])
        return sorted(out)

    # ---------- one company ----------
    def save(self, symbol: str, figures: dict) -> dict:
        old = self.store.get(book.FIGURES, symbol) or {}
        figures["quarters"] = dict(sorted({**(old.get("quarters") or {}), **(figures.get("quarters") or {})}.items())[-8:])
        figures["stalled"] = stalled(figures["quarters"])
        book.save(self.store, book.FIGURES, symbol, {**figures, "read": now_iso(), "reading": READING})
        return figures

    def refresh(self, today_prices: dict | None = None, held: list[str] | tuple | None = ()) -> list[str]:
        """Listed companies whose figures are missing or a week old, and those whose new results were filed. Returns the ones with new results.
        `held` None: his trades could not be read, so no stock is moved off the list."""
        have, out = book.by_symbol(self.store, book.FIGURES), []
        for sym, row in book.followed(self.store).items():
            due = book.state(self.store, f"DUE#{sym}")
            waiting = bool(due.get("since")) and (self.now.date() - date.fromisoformat(due["since"])).days <= DUE_DAYS
            old = have.get(sym) or {}
            week_ago = (self.now - timedelta(days=READ_AGAIN)).astimezone(timezone.utc).isoformat()
            if old.get("reading") == READING and not waiting and old.get("read", "") > week_ago:
                continue
            isin = self.store.isin_for(sym)
            if not isin or not self.store.once(f"growthread#{READING}#{sym}#{self.now.date()}", days=2):
                continue
            today_prices = today_prices if today_prices is not None else next(iter(self._recent(1)), {})
            price = today_prices[sym].candle.close if sym in today_prices else 0.0
            try:
                new = self.save(sym, Company(isin, price, self.get, today=self.now.date(), known=old.get("raw")).read())
            except upstox.UpstoxError as e:
                log.warning("figures of %s: %s", sym, e)
                continue
            if old.get("quarter") and (new.get("quarter") or "") > old["quarter"]:
                book.save(self.store, book.STATE, f"DUE#{sym}", {"since": None})
                self._new_results(sym, new, held is None or sym in held)
                out.append(sym)
        return out

    def _new_results(self, sym: str, f: dict, held: bool) -> None:
        q = next((c for c in f["checks"] if c["key"] == "quarter"), {})
        bad = [c["text"] for c in f["checks"] if c["ok"] is False and not c.get("trap")]
        why = weakened(f)
        if why and not held:
            book.change(self.store, sym, stage="dropped", dropped_by="results", out_quarter=f["quarter"], note=f"Moved off the list on new results. {why}.")
            title, tail = f"{sym}: moved off your list", f"{why}. You don't hold it, so there is nothing to do. Add it back if you disagree."
        elif f["stalled"]:
            title, tail = f"{sym}: growth has stalled", "Growth was under 10% two quarters in a row. If you hold it, that is a reason to sell."
        elif bad:
            title, tail = f"{sym}: results are out, it no longer passes", f"{bad[0]}." + (" You hold it: it stays on the list, and your sell rule is unchanged." if held else "")
        else:
            title, tail = f"{sym}: good results", "It passes every check. If you hold a half amount and the price is above your buy, this is the time to add the rest."
        self.store.add_alert("growth_results", title, f"{q.get('text', '')}. {tail}", symbol=sym, dedupe=f"growthresults#{sym}#{f['quarter']}")

    # ---------- the search ----------
    def run(self) -> dict:
        key = season(self.now.date()).isoformat()
        st = book.state(self.store, "SCREEN")
        fresh = st.get("season") == key and st.get("reading") == READING
        if fresh and st.get("finished"):
            return {"skipped": f"done for {key}"}
        if self._busy():
            return {"skipped": "left to live prices and the evening scan"}
        try:
            if not fresh:
                queue = self._queue()
                st = {"season": key, "reading": READING, "started": now_iso(), "queue": queue, "total": len(queue), "found": 0, "new": 0, "names": [], "unread": 0, "finished": None}
            st["note"] = ""
            while st["queue"]:
                self._one(st, *st["queue"][0])
                st["queue"].pop(0)
            st["finished"] = now_iso()
            self._done(st)
        except Stop as e:
            st["note"] = str(e)
        if st.get("reading") == READING and st.get("season") == key:
            book.save(self.store, book.STATE, "SCREEN", st)
        return {"season": key, "left": len(st.get("queue") or []), **{k: st.get(k) for k in ("total", "found", "new", "names", "unread", "note")}}

    def _one(self, st: dict, sym: str, isin: str, price: float) -> None:
        try:
            f = Company(isin, price, self.get, strict=True, today=self.now.date(), known=(self.store.get(book.FIGURES, sym) or {}).get("raw")).read()
        except upstox.UpstoxError:
            st["unread"] += 1
            return
        row = book.get(self.store, sym)
        if not f["passed"]:
            if any(c["ok"] is None for c in f["checks"][:3]) and not f.get("year_sales"):
                st["unread"] += 1
            elif row and row["by"] == "screen" and row["stage"] == "found":  # his own picks and approvals are never dropped here
                why = next((c["text"] for c in f["checks"] if c["ok"] is not True and not c.get("trap")), "")
                book.change(self.store, sym, stage="dropped", dropped_by="screen", note=f"Didn't pass the last search. {why}.")
            return
        st["found"] += 1
        st["names"].append(sym)
        self.store.save_instrument(isin, symbol=sym)
        self.save(sym, f)
        if row is None:
            if book.add(self.store, sym, by="screen", name=(self.store.instrument(isin) or {}).get("name") or ""):
                self._found(st, sym, f)
        elif row["stage"] == "dropped" and self._back(row, f):
            book.change(self.store, sym, stage="found", dropped_by=None, note="")
            if row["dropped_by"] != "screen":
                self._found(st, sym, f)

    def quiet_get(self, *a, **kw):
        """`get`, but not while live prices or the evening scan need Upstox."""
        if self._busy():
            raise Stop("left to live prices and the evening scan")
        return self.get(*a, **kw)

    def _busy(self) -> bool:
        """Live prices and the evening scan share Upstox's request limit with the search, so it waits for them."""
        market = is_trading_day(self.now.date()) and MARKET[0] <= self.now.time() < MARKET[1]
        return market or EVENING[0] <= self.now.hour < EVENING[1]

    def _found(self, st: dict, sym: str, f: dict) -> None:
        """A find is not on the list, so its alert is the way to it: it opens the stock, where he can add it."""
        st["new"] += 1
        q = next((c["text"] for c in f["checks"] if c["key"] == "quarter"), "")
        warn = [c["text"] for c in f["checks"] if c.get("trap") and c["ok"] is False]
        self.store.add_alert("growth_screen", f"{sym} passes your multibagger screen", f"{q}. " + (f"Look at this first: {warn[0]}. " if warn else "") + "Open it to add it to your list.",
                             symbol=sym, link=f"/?alert=find&symbol={quote(sym)}", dedupe=f"growthfind#{sym}#{f['quarter']}")

    @staticmethod
    def _back(row: dict, f: dict) -> bool:
        """A dropped company that passes again: what the search dropped itself comes back, what was dropped for a reason only with
        newer results, and what he dropped never."""
        by = row.get("dropped_by")
        return by == "screen" or by in ("review", "results") and (f.get("quarter") or "") > (row.get("out_quarter") or FIRST_QUARTER)

    def _done(self, st: dict) -> None:
        read = st["total"] - st["unread"]
        if read * 2 < st["total"]:
            self.store.add_alert("data", "The multibagger search could not read most companies",
                                 f"Upstox had figures for {read} of {st['total']} companies. The list is not complete.", dedupe=f"growthscreen#{READING}#{st['season']}")
