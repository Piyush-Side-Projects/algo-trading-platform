"""What runs against Kite on a schedule. Read-only plus price alerts; no orders are ever placed or changed.

- morning(): 8:30 AM IST, an alert (bell now, Telegram and push next) with the link to start the day's Kite login.
- poll(): every 5 minutes in market hours. New fills become a journal entry waiting for the feelings check-in and a
  "fill" alert; open positions / holdings that match an entry call get management alerts (stop level hit, T1 reached:
  sell half and move the stop to breakeven, final target reached). Each alert is sent once (conditional writes).
- sync_price_alerts(): after the evening scan, Kite price alerts at each Radar stock's buy zone ("LTP <= top of the
  zone"), so Kite itself pings the phone when price arrives. Only alerts named "algo …" are touched; Piyush's own
  alerts are left alone and counted against the 500-alert limit.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone

from app.cloud.store import Store
from app.kite.client import KiteClient

IST = timezone(timedelta(hours=5, minutes=30))
PREFIX = "algo "
KITE_ALERT_LIMIT = 500
KEEP_FREE = 50  # never use the last 50 slots, so Piyush can still add his own alerts
OPEN, CLOSE = time(9, 15), time(15, 35)


def in_market_hours(now: datetime) -> bool:
    t = now.astimezone(IST)
    return t.weekday() < 5 and OPEN <= t.time() <= CLOSE


def morning(store: Store, ui_origin: str, today: date) -> dict | None:
    return store.add_alert("kite_login", "Log in to Kite for today",
                           f"Tap to log in to Zerodha: {ui_origin.rstrip('/')}/api/kite/login . "
                           "Without it the app can't read today's orders, fills or set price alerts.",
                           dedupe=f"kite_login#{today.isoformat()}", link=f"{ui_origin.rstrip('/')}/api/kite/login")


def _alert_name(symbol: str) -> str:
    return f"{PREFIX}{symbol} buy zone"


def sync_price_alerts(store: Store, kite: KiteClient, rows: list[dict]) -> dict:
    existing = [a for a in kite.alerts() if a.get("status") == "enabled"]
    ours = {a["lhs_tradingsymbol"]: a for a in existing if str(a.get("name", "")).startswith(PREFIX)}
    others = len(existing) - len(ours)
    room = max(0, KITE_ALERT_LIMIT - KEEP_FREE - others)
    radar = sorted((r for r in rows if r.get("list") == "radar" and r.get("zone_high")), key=lambda r: (-(r.get("passed") or 0), r["symbol"]))
    wanted = {r["symbol"]: round(float(r["zone_high"]), 2) for r in radar[:room]}
    created = modified = deleted = 0
    stale = [a["uuid"] for sym, a in ours.items() if sym not in wanted]
    if stale:
        kite.delete_alerts(stale)
        deleted = len(stale)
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


def _latest_entry_calls(store: Store) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for c in store.calls(limit=200):  # newest first
        if c.get("kind") == "entry" and c["symbol"] not in out:
            out[c["symbol"]] = c
    return out


def poll(store: Store, kite: KiteClient, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    fills = 0
    for t in kite.trades() or []:
        if not store.once(f"fill#{t['trade_id']}", days=400):
            continue
        fills += 1
        side = "Bought" if t.get("transaction_type") == "BUY" else "Sold"
        ts = str(t.get("fill_timestamp") or t.get("exchange_timestamp") or now.isoformat())
        store.put({"pk": f"JOURNAL#{now.astimezone(IST):%Y-%m}", "sk": f"TRADE#{ts}#{t['trade_id']}", "trade_id": str(t["trade_id"]),
                   "order_id": str(t.get("order_id")), "symbol": t["tradingsymbol"], "side": t.get("transaction_type"),
                   "quantity": int(t.get("quantity") or 0), "price": float(t.get("average_price") or 0), "product": t.get("product"),
                   "filled_at": ts, "check_in": "pending"})
        store.add_alert("fill", f"{side} {t.get('quantity')} {t['tradingsymbol']} at ₹{float(t.get('average_price') or 0):,.2f}",
                        "Open the app for the new-trade check-in (how you feel, and the plan).", symbol=t["tradingsymbol"],
                        dedupe=f"fill#{t['trade_id']}")

    held: dict[str, float] = {}
    for p in (kite.positions() or {}).get("net", []):
        if int(p.get("quantity") or 0) > 0:
            held[p["tradingsymbol"]] = float(p["last_price"])
    for h in kite.holdings() or []:
        if int(h.get("quantity") or 0) + int(h.get("t1_quantity") or 0) > 0:
            held.setdefault(h["tradingsymbol"], float(h["last_price"]))
    calls = _latest_entry_calls(store)
    mgmt = 0
    for sym, ltp in held.items():
        c = calls.get(sym)
        if not c or not c.get("stop") or not c.get("t1"):
            continue
        checks = [("stop", ltp <= c["stop"], f"{sym} at its stop level ₹{c['stop']:,.2f}",
                   f"Last price ₹{ltp:,.2f}. The plan says exit: the setup is invalid below the stop."),
                  ("t1", ltp >= c["t1"], f"{sym} reached T1 ₹{c['t1']:,.2f}",
                   f"Last price ₹{ltp:,.2f}. Plan: sell half and move the stop to breakeven (₹{c.get('entry') or 0:,.2f})."),
                  ("final", bool(c.get("final")) and ltp >= (c.get("final") or 0), f"{sym} reached the final target ₹{(c.get('final') or 0):,.2f}",
                   f"Last price ₹{ltp:,.2f}. Plan: close the rest.")]
        for kind, hit, title, body in checks:
            if hit and store.add_alert(f"manage_{kind}", title, body, symbol=sym, dedupe=f"{kind}#{c['id']}"):
                mgmt += 1
    return {"new_fills": fills, "management_alerts": mgmt, "held": len(held)}
