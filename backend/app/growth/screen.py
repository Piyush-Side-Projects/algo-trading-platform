"""The search for new companies: every normal NSE stock with enough trading, once after each results season, on the figures in
figures.py. About 1,000 companies take a few runs of the job (news.py runs beside it every 30 minutes), because Upstox allows
2,000 requests in 30 minutes and the evening scan needs some of them. What is left is stored and the next run goes on.

Companies already on the list are read again when their results are filed (news.py puts them in DUE), not only at the screen."""
from __future__ import annotations

import logging
import time
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from statistics import median

from app.cloud.store import Store, now_iso
from app.data import nse_eod, upstox
from app.growth import book
from app.growth.figures import Company, Get, stalled

log = logging.getLogger(__name__)
IST = timezone(timedelta(hours=5, minutes=30))
SEASONS = ((2, 16), (6, 1), (8, 16), (11, 16))  # the day after the last date for results of each quarter
MIN_TURNOVER = 5e7  # ₹5 crore a day, the middle of the last 5 sessions
REQUESTS = 600  # to Upstox in one run
IN_A_ROW = 15  # failures: Upstox is down, stop and go on next time
READING = 2  # raise it when figures.py reads differently: what was read before is read again
DUE_DAYS = 12  # how long to wait for filed results to show up at Upstox
EVENING = (18, 20)  # IST hours left to the evening scan


class Stop(Exception):
    """No requests or time left in this run, or Upstox doesn't answer."""


def season(today: date) -> date:
    """The latest screen day on or before `today`."""
    days = [date(y, m, d) for y in (today.year - 1, today.year) for m, d in SEASONS]
    return max(d for d in days if d <= today)


def next_season(today: date) -> date:
    return min(d for d in (date(y, m, dd) for y in (today.year, today.year + 1) for m, dd in SEASONS) if d > today)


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

    def refresh(self, today_prices: dict | None = None) -> list[str]:
        """Listed companies without (up-to-date) figures, and those whose new results were filed. Returns the ones with new results."""
        have, out = book.by_symbol(self.store, book.FIGURES), []
        for sym, row in book.followed(self.store).items():
            due = book.state(self.store, f"DUE#{sym}")
            waiting = bool(due.get("since")) and (self.now.date() - date.fromisoformat(due["since"])).days <= DUE_DAYS
            if (have.get(sym) or {}).get("reading") == READING and not waiting:
                continue
            isin = self.store.isin_for(sym)
            if not isin or not self.store.once(f"growthread#{READING}#{sym}#{self.now.date()}", days=2):
                continue
            today_prices = today_prices if today_prices is not None else next(iter(self._recent(1)), {})
            price = today_prices[sym].candle.close if sym in today_prices else 0.0
            try:
                new = self.save(sym, Company(isin, price, self.get, today=self.now.date()).read())
            except upstox.UpstoxError as e:
                log.warning("figures of %s: %s", sym, e)
                continue
            if waiting and new.get("quarter") and new["quarter"] != (have.get(sym) or {}).get("quarter"):
                book.save(self.store, book.STATE, f"DUE#{sym}", {"since": None})
                self._results_alert(sym, new)
                out.append(sym)
        return out

    def _results_alert(self, sym: str, f: dict) -> None:
        q = next((c for c in f["checks"] if c["key"] == "quarter"), {})
        bad = [c["text"] for c in f["checks"] if c["ok"] is False]
        if f["stalled"]:
            title, tail = f"{sym}: growth has stalled", "Growth was under 10% two quarters in a row. If you hold it, that is a reason to sell."
        elif bad:
            title, tail = f"{sym}: results are out, it no longer passes", f"{bad[0]}."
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
        if EVENING[0] <= self.now.hour < EVENING[1]:
            return {"skipped": "left to the evening scan"}
        try:
            if not fresh:
                queue = self._queue()
                st = {"season": key, "reading": READING, "started": now_iso(), "queue": queue, "total": len(queue), "found": 0, "new": 0, "unread": 0, "finished": None}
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
        return {"season": key, "left": len(st.get("queue") or []), **{k: st.get(k) for k in ("total", "found", "new", "unread", "note")}}

    def _one(self, st: dict, sym: str, isin: str, price: float) -> None:
        try:
            f = Company(isin, price, self.get, strict=True, today=self.now.date()).read()
        except upstox.UpstoxError:
            st["unread"] += 1
            return
        row = book.get(self.store, sym)
        if not f["passed"]:
            if any(c["ok"] is None for c in f["checks"][:3]) and not f.get("year_sales"):
                st["unread"] += 1
            elif row and row["by"] == "screen" and row["stage"] == "found":  # his own picks and approvals are never dropped here
                why = next((c["text"] for c in f["checks"] if c["ok"] is not True), "")
                book.change(self.store, sym, stage="dropped", dropped_by="screen", note=f"Didn't pass the last screen. {why}.")
            return
        st["found"] += 1
        self.store.save_instrument(isin, symbol=sym)
        self.save(sym, f)
        if row is None:
            st["new"] += book.add(self.store, sym, by="screen", name=(self.store.instrument(isin) or {}).get("name") or "")
        elif row["stage"] == "dropped" and row.get("dropped_by") in ("screen", "review") and (row.get("changed") or "")[:10] < st["season"]:
            book.change(self.store, sym, stage="found", dropped_by=None, note="")

    def _done(self, st: dict) -> None:
        read = st["total"] - st["unread"]
        if read * 2 < st["total"]:
            self.store.add_alert("data", "The multibagger screen could not read most companies",
                                 f"Upstox had figures for {read} of {st['total']} companies. The list is not complete.", dedupe=f"growthscreen#{READING}#{st['season']}")
            return
        self.store.add_alert("growth_screen", f"Multibagger screen: {st['new']} new {'company' if st['new'] == 1 else 'companies'} to check",
                             f"{st['found']} of {read} companies passed on their results. They are kept apart under the Multibagger list. Add only the ones you want to follow.", dedupe=f"growthscreen#{READING}#{st['season']}")
