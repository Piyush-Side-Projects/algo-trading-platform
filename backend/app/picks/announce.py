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
from app.picks import exits, timing
from app.picks.orders import BuyOrder, buy_text, is_buy

log = logging.getLogger(__name__)
IST = timezone(timedelta(hours=5, minutes=30))


def _week(as_of: str) -> str:
    return "{}-{}".format(*date.fromisoformat(as_of).isocalendar()[:2])


def _key(r: dict, as_of: str) -> str:
    """A buy for the open is new once a week, a lower price that is asked once, from the evening it was first asked."""
    b = r.get("buy") or {}
    return f"{b['kind']}#{b['since']}" if b.get("since") else _week(as_of)


def in_time(as_of: str, now: datetime) -> bool:
    """The open these buys are for hasn't been yet."""
    return now < datetime.combine(next_session(date.fromisoformat(as_of)), OPEN, IST)


def record(store: Store, rows: list[dict], as_of: str) -> list[dict]:
    """Every call is kept, so the setup can be judged on them; one a week while a stock stays a buy. The buys, as given."""
    buys, waiting = [r for r in rows if is_buy(r)], timing.waits(store)
    if new := {r["symbol"]: {k: r["buy"][k] for k in ("price", "since", "until")} for r in buys if (r.get("buy") or {}).get("kind") == "limit" and r["symbol"] not in waiting}:
        timing.save(store, waiting | new)
    for r in buys:
        if not store.once(f"call#{r['isin']}#{_key(r, as_of)}"):
            continue
        ask = b if (b := r.get("buy") or {}).get("kind") == "limit" else {}
        model, price = exits.NOTICE if r.get("notice") else exits.MODEL, ask.get("price") or r["close"]
        stop = exits.stop_for(price, model)
        # `t1` only scores the call in the Report (up 2x the risk before the stop); nothing is sold there but a notice
        store.add_call({"symbol": r["symbol"], "isin": r["isin"], "kind": "entry", "model": model, "as_of": as_of, "entry": price, "stop": stop,
                        "t1": exits.target_for(price) if model == exits.NOTICE else round(price + 2 * (price - stop), 2),
                        "reason": r["reason"], "theme": r.get("theme"), "pick": r.get("pick"), "wrong_if": r.get("wrong_if"), "until": ask.get("until")})
    return buys


def call_off(store: Store, rows: list[dict], held: set[str]) -> None:
    """A lower price waits as an order on Kite: when its stock no longer passes, that order has to go, and the wait is over."""
    waiting, by = timing.waits(store), {r["symbol"]: r for r in rows}
    if not any(r.get("pick") for r in rows):  # no company was read tonight: that says nothing about these
        return
    ended = [s for s in waiting if (by.get(s) or {}).get("list") != "opportunity"]
    for s in ended:
        if s not in held:
            store.add_alert("opportunity", f"Cancel your buy order for {s}", f"If you set it at ₹{waiting[s]['price']:,.2f} on Kite, take it off. "
                            + (by[s]["reason"] if s in by else "Its profit growth, size or trading no longer passes."), symbol=s, dedupe=f"cancel#{s}#{waiting[s]['since']}")
    if ended:
        timing.save(store, {s: w for s, w in waiting.items() if s not in ended})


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
        store.add_alert("opportunity", title, body + warn, symbol=o.symbol, dedupe=f"pick#{r['isin']}#{_key(r, as_of)}")
    unsized = [r for r in buys if r["symbol"] not in done]
    for r in unsized:
        store.add_alert("opportunity", f"Ask ₹{r['buy']['price']:,.2f} for {r['symbol']}" if (r.get("buy") or {}).get("kind") == "limit" else f"Buy {r['symbol']} at the next open", f"{r['reason']} Open the app to see how much to buy.", symbol=r["symbol"],
                        dedupe=f"pick#{r['isin']}#{_key(r, as_of)}")
    call_off(store, rows, held)
    waiting = [r for r in rows if r["list"] == "radar" and r.get("ready") and r.get("open") and r["symbol"] not in held]
    for r in waiting:
        asks = "; ".join(f"{c['text'][0].lower()}{c['text'][1:]} ({c['look'][0].lower()}{c['look'][1:]})" for c in r["company"] if c["ok"] is None)
        store.add_alert("pick_check", f"{r['symbol']} waits for {r['open']} open {'check' if r['open'] == 1 else 'checks'}",
                        f"Its price is ready. Still open: {asks}. The app could not answer {'this' if r['open'] == 1 else 'these'} from the filings yet. Read them on NSE and tick them in the app.",
                        symbol=r["symbol"], dedupe=f"pickcheck#{r['isin']}#{as_of[:7]}")
    return {"go": go, "unsized": unsized, "left": [o for o in orders if o.state not in ("buy", "login", "held")], "waiting": waiting}
