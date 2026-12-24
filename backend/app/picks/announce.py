"""Records tonight's buys and tells him about them. Run by the evening scan, and again whenever a company check is answered after it
(the results are read later in the evening, or he ticks a check): the stock can turn into a buy then. Each goes out once a week."""
from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from typing import Any

from app.calls.breakout import next_session
from app.cloud.store import Store
from app.market_calendar import OPEN
from app.picks import exits
from app.picks.orders import BuyOrder, buy_text, is_buy

log = logging.getLogger(__name__)
IST = timezone(timedelta(hours=5, minutes=30))


def _week(as_of: str) -> str:
    return "{}-{}".format(*date.fromisoformat(as_of).isocalendar()[:2])


def in_time(as_of: str, now: datetime) -> bool:
    """The open these buys are for hasn't been yet."""
    return now < datetime.combine(next_session(date.fromisoformat(as_of)), OPEN, IST)


def record(store: Store, rows: list[dict], as_of: str) -> list[dict]:
    """Every call is kept, so the setup can be judged on them; one a week while a stock stays a buy. The buys, as given."""
    buys = [r for r in rows if is_buy(r)]
    for r in buys:
        if not store.once(f"call#{r['isin']}#{_week(as_of)}"):
            continue
        model, price = exits.NOTICE if r.get("notice") else exits.MODEL, r["close"]
        stop = exits.stop_for(price, model)
        # `t1` only scores the call in the Report (up 2x the risk before the stop); nothing is sold there but a notice
        store.add_call({"symbol": r["symbol"], "isin": r["isin"], "kind": "entry", "model": model, "as_of": as_of, "entry": price, "stop": stop,
                        "t1": exits.target_for(price) if model == exits.NOTICE else round(price + 2 * (price - stop), 2),
                        "reason": r["reason"], "theme": r.get("theme"), "pick": r.get("pick"), "wrong_if": r.get("wrong_if")})
    return buys


def announce(store: Store, rows: list[dict], as_of: str, size: Callable[[list[dict]], list[BuyOrder]] | None = None, held: set[str] | frozenset = frozenset()) -> dict[str, Any]:
    """`rows`: the scan, sorted out. `size`: orders.plan on the real account; without it the alerts carry no share count."""
    buys, by = [r for r in record(store, rows, as_of) if r["symbol"] not in held], {r["symbol"]: r for r in rows}
    orders: list[BuyOrder] = []
    if size and buys:
        try:
            orders = size(rows)
        except Exception:  # the alerts still go out, without a count
            log.exception("sizing failed")
    done, go = {o.symbol for o in orders}, [o for o in orders if o.state in ("buy", "login")]
    for o in go:
        r = by[o.symbol]
        title, body = buy_text(o, r)
        warn = "".join(f" {b['label']}." for b in r.get("badges", []) if b.get("level") == "warn")
        store.add_alert("opportunity", title, body + warn, symbol=o.symbol, dedupe=f"pick#{r['isin']}#{_week(as_of)}")
    unsized = [r for r in buys if r["symbol"] not in done]
    for r in unsized:
        store.add_alert("opportunity", f"Buy {r['symbol']} at the next open", f"{r['reason']} Open the app to see how much to buy.", symbol=r["symbol"],
                        dedupe=f"pick#{r['isin']}#{_week(as_of)}")
    waiting = [r for r in rows if r["list"] == "radar" and r.get("ready") and r.get("open") and r["symbol"] not in held]
    for r in waiting:
        asks = "; ".join(f"{c['text'][0].lower()}{c['text'][1:]} ({c['look'][0].lower()}{c['look'][1:]})" for c in r["company"] if c["ok"] is None)
        store.add_alert("pick_check", f"{r['symbol']} waits for {r['open']} open {'check' if r['open'] == 1 else 'checks'}",
                        f"Its price is ready. Still open: {asks}. The app could not answer {'this' if r['open'] == 1 else 'these'} from the filings yet. Read them on NSE and tick them in the app.",
                        symbol=r["symbol"], dedupe=f"pickcheck#{r['isin']}#{as_of[:7]}")
    return {"go": go, "unsized": unsized, "left": [o for o in orders if o.state not in ("buy", "login", "held")], "waiting": waiting}
