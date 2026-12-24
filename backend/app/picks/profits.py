"""Profit growth of every NSE company, without reading a single result: company value / P/E = the profit of its last four quarters. NSE
publishes both every day, so the same sum on the files of 6 and 12 months ago gives the growth. A one-time gain is in there too, and
company.py looks for that. A company with a loss has no P/E and drops out."""
from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta

from app.cloud.store import now_iso
from app.data.nse_eod import DayReport, NotPublished, NseError
from app.growth.news import classify

BUNDLE = "picks"  # backtest/store.py: {"as_of", "stocks": symbol -> [value, P/E, growth in a year, growth in 6 months], "news", "notices"}
YEAR, HALF = 365, 182
BACK = 8  # days to look back for a file: holidays, or tonight's not out yet
NEWS_DAYS = 3  # sessions a piece of news counts for
STALE_DAYS = 10

Report = Callable[[date], DayReport]
Pe = Callable[[date], dict[str, float]]


def snapshot(day: date, report: Report, pe: Pe) -> tuple[date, dict[str, tuple[float, float]], DayReport]:
    """(day, symbol -> (value, P/E), the report) of the newest day up to `day` with both files."""
    for back in range(BACK):
        d = day - timedelta(days=back)
        if d.weekday() >= 5:
            continue
        try:
            ratios, rep = pe(d), report(d)
        except NotPublished:
            continue
        return d, {s: (cap, ratios[s]) for s, cap in rep.caps.items() if s in ratios}, rep
    raise NseError(f"no company value and P/E files up to {day}")


def news_of(rep: DayReport) -> dict[str, str]:
    """Symbol -> what is new in a few words: an order, new capacity or a purchase. What the test counted as news."""
    out: dict[str, str] = {}
    for sym, text in rep.news:
        level, kind, title = classify(text) or ("", "", "")
        if level != "serious" and kind in ("order", "capacity"):
            out[sym] = title
        elif text.startswith("Acquisition"):
            out.setdefault(sym, "It is buying a business")
    return out


def notices_of(rep: DayReport) -> dict[str, str]:
    """Symbol -> "bonus shares" or "a stock split": boards that will meet to decide on one. Meetings that are over don't count."""
    out = {}
    for sym, text in rep.news:
        low = text.lower()
        if low.startswith("board meeting intimation"):
            if "bonus" in low:
                out[sym] = "bonus shares"
            elif "split" in low or "sub-division" in low or "subdivision" in low:
                out[sym] = "a stock split"
    return out


def read(today: date, report: Report, pe: Pe, old: dict | None = None) -> dict:
    """Tonight's bundle. `old`: the last one, whose news of the days before is kept."""
    day, now, rep = snapshot(today, report, pe)
    _, year, _ = snapshot(day - timedelta(days=YEAR), report, pe)
    _, half, _ = snapshot(day - timedelta(days=HALF), report, pe)
    profit = lambda table, sym: table[sym][0] / table[sym][1] if sym in table else None
    grew = lambda sym, then: round(profit(now, sym) / was - 1, 4) if (was := profit(then, sym)) else None
    stocks = {s: [round(cap, 1), ratio, grew(s, year), grew(s, half)] for s, (cap, ratio) in now.items()}
    news = {d: n for d, n in ((old or {}).get("news") or {}).items() if d < day.isoformat()}
    back = day
    while len([d for d in news if d < day.isoformat()]) < NEWS_DAYS - 1 and (day - back).days < BACK:
        back -= timedelta(days=1)
        if back.weekday() < 5 and back.isoformat() not in news:
            try:
                news[back.isoformat()] = news_of(report(back))
            except NotPublished:
                continue
    news[day.isoformat()] = news_of(rep)
    return {"as_of": day.isoformat(), "read": now_iso(), "stocks": stocks, "news": {d: news[d] for d in sorted(news)[-NEWS_DAYS:]}, "notices": notices_of(rep)}


def fresh(bundle: dict | None, today: date) -> bool:
    return bool(bundle) and (today - date.fromisoformat(bundle["as_of"])).days <= STALE_DAYS
