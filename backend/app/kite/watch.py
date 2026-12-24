"""What runs against Kite on a schedule. Read-only plus price alerts; no orders are ever placed or changed.

- morning(): 8:30 AM IST, an alert (bell now, Telegram and push next) with the link to start the day's Kite login.
- poll(): every 5 minutes in market hours, through the trade desk (app/calls/desk.py): new fills are booked (saved in
  DynamoDB) with a "fill" alert that asks for the check-in and says where to set the stop-loss; holdings from before
  the app are adopted; then every open position's management call from the chart becomes an alert when it asks for
  a change: move the stop-loss (breakeven at T1, trail under a new higher low), book the partial, or exit. The app
  never changes the stop-loss or GTT on Kite itself; the alert says what to change. Each alert is sent once.
- sync_price_alerts(): after the evening scan, deletes the price alerts the app set on Kite for the old buy zones. The live
  rules decide on the day's close, so no price during the day asks for a buy. It still sets one for a Radar row with a buy
  zone (`zone_high`), which no row has now. Only alerts named "algo …" are touched; Piyush's own alerts are left alone.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone

from app.cloud.store import Store
from app.market_calendar import is_trading_day
from app.kite.client import KiteClient

IST = timezone(timedelta(hours=5, minutes=30))
PREFIX = "algo "
KITE_ALERT_LIMIT = 500
KEEP_FREE = 50  # never use the last 50 slots, so Piyush can still add his own alerts
OPEN, CLOSE = time(9, 15), time(15, 35)


def in_market_hours(now: datetime) -> bool:
    """Trading days only (weekends and NSE holidays skipped), 9:15 to 15:35 IST so the last fills are read."""
    t = now.astimezone(IST)
    return is_trading_day(t.date()) and OPEN <= t.time() <= CLOSE


def morning(store: Store, ui_origin: str, today: date) -> dict | None:
    return store.add_alert("kite_login", "Log in to Kite for today",
                           f"Tap to log in to Zerodha: {ui_origin.rstrip('/')}/api/kite/login . "
                           "Without it the app can't read today's orders, fills or set price alerts.",
                           dedupe=f"kite_login#{today.isoformat()}", link=f"{ui_origin.rstrip('/')}/api/kite/login")


def _alert_name(symbol: str) -> str:
    return f"{PREFIX}{symbol} buy zone"


def _ours(a: dict) -> bool:
    return str(a.get("name", "")).startswith(PREFIX)


def clear_triggered_alerts(kite: KiteClient, alerts: list[dict] | None = None) -> int:
    """Kite disables a simple alert once it fires. Ours are deleted instead (Piyush's ask), so the Alerts tab never
    fills with disabled copies; the next scan sets a fresh one if the stock is still on Radar."""
    done = [a["uuid"] for a in (kite.alerts() if alerts is None else alerts) if _ours(a) and a.get("status") != "enabled"]
    kite.delete_alerts(done)
    return len(done)


def sync_price_alerts(store: Store, kite: KiteClient, rows: list[dict]) -> dict:
    alerts = kite.alerts()
    deleted = clear_triggered_alerts(kite, alerts)
    existing = [a for a in alerts if a.get("status") == "enabled"]
    ours: dict[str, dict] = {}
    dupes = []
    for a in existing:
        if _ours(a):
            if a["lhs_tradingsymbol"] in ours:
                dupes.append(a["uuid"])  # one alert per stock
            else:
                ours[a["lhs_tradingsymbol"]] = a
    others = len(existing) - len(ours) - len(dupes)
    room = max(0, KITE_ALERT_LIMIT - KEEP_FREE - others)
    radar = sorted((r for r in rows if r.get("list") == "radar" and r.get("zone_high")), key=lambda r: (-(r.get("passed") or 0), r["symbol"]))
    wanted = {r["symbol"]: round(float(r["zone_high"]), 2) for r in radar[:room]}
    created = modified = 0
    stale = dupes + [a["uuid"] for sym, a in ours.items() if sym not in wanted]
    if stale:
        kite.delete_alerts(stale)
        deleted += len(stale)
    for sym, price in wanted.items():
        a = ours.get(sym)
        if a is None:
            kite.create_alert(_alert_name(sym), sym, "<=", price)
            created += 1
        elif abs(float(a.get("rhs_constant") or 0) - price) > 0.005 or a.get("operator") != "<=":
            kite.modify_alert(a["uuid"], _alert_name(sym), sym, "<=", price)
            modified += 1
    out = {"created": created, "modified": modified, "deleted": deleted, "active": len(wanted),
           "skipped_for_limit": max(0, len(radar) - len(wanted))}
    store.put({"pk": "KITE", "sk": "ALERTS", **out, "synced": datetime.now(timezone.utc).isoformat()})
    return out


def _rs(x: float | None) -> str:
    return f"₹{(x or 0):,.2f}"


def poll(store: Store, desk, now: datetime | None = None) -> dict:
    """desk: app.calls.desk.TradeDesk reading the Kite account."""
    now = now or datetime.now(timezone.utc)
    res = desk.sync()
    if not res.connected:
        return {"skipped": res.message}
    g = desk.gate
    for ci in res.booked:
        side = "Bought" if ci.side == "BUY" else "Sold"
        plan = g.plans.get(ci.plan_id or "")
        body = "Open the app for the new-trade check-in (how you feel, and the plan)."
        if plan and ci.phase == "before":
            sell = f" and a sell order at {_rs(plan.targets[-1].price)}" if plan.entry_model == "notice" else ""
            body = f"Set the stop-loss (SL or GTT) at {_rs(plan.stop)}{sell} on Kite. " + body
        store.add_alert("fill", f"{side} {ci.quantity} {ci.symbol} at {_rs(ci.price)}", body, symbol=ci.symbol, dedupe=f"fill#{ci.id}")
    day = now.astimezone(IST).date().isoformat()
    for sym in res.adopted:
        plan = g.open_plan_for(sym)
        if plan:
            store.add_alert("adopted", f"Now tracking {sym}", f"Held before the app, taken over at {_rs(plan.entry)}. "
                            f"Set the stop-loss (SL or GTT) at {_rs(plan.stop)} on Kite"
                            + (". It is on your Multibagger list, so it is held for the long run." if plan.entry_model == "multibagger"
                               else f"; target {_rs(plan.targets[-1].price)}."),
                            symbol=sym, dedupe=f"adopt#{sym}#{day}")
    for sym in res.closed_outside:
        store.add_alert("closed_outside", f"{sym} is no longer on Kite", "Booked out at the last price. Add a note in the journal.",
                        symbol=sym, dedupe=f"closed#{sym}#{day}")
    return {"new_fills": res.new_fills, "adopted": len(res.adopted), "closed_outside": len(res.closed_outside),
            "management_alerts": management_alerts(store, desk.calls())}


def management_alerts(store: Store, calls: list) -> int:
    """An alert for every open trade whose call asks for something, once each."""
    mgmt = 0
    for c in calls:
        if not c.plan_id or c.action in ("hold", "no_plan"):
            continue
        if c.action == "move_stop":
            title, key = f"{c.symbol}: change the stop-loss to {_rs(c.stop)} on Kite", f"stop#{c.plan_id}#{c.stop}"
            body = f"{c.detail} Update the SL or GTT order on Kite; the app does not change it for you."
        elif c.action == "book_partial":
            title, key = f"{c.symbol}: {c.headline}", f"t1#{c.plan_id}"
            body = f"{c.detail} Sell {c.book_quantity} on Kite, then change the stop-loss to {_rs(c.stop)}."
        else:  # exit
            title, key = f"{c.symbol}: {c.headline}", f"exit#{c.plan_id}#{c.exit_reason}"
            body = f"{c.detail} Sell on Kite and cancel the open SL or GTT order."
            if c.exit_reason in ("average", "trail", "time_stop", "results"):  # the headline says "at the next open" only on the evening it is met
                body = f"{c.detail} Sell at the market open on Kite, then cancel the open SL or GTT order."
        if store.add_alert(f"manage_{c.action}", title, body, symbol=c.symbol, dedupe=key):
            mgmt += 1
    return mgmt
