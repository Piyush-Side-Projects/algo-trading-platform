"""AWS Lambda entry points (see infra/terraform/lambda.tf).

api      the FastAPI app behind the Lambda function URL (the Pages Function forwards /api/* here)
evening  the 6:30 PM IST scan; invoke by hand with {"refresh_universe": true} to re-run the weekly filters now.
         Afterwards, alerts for the open trades the sell rule wants sold at the next open, then the Dashboard tab's numbers.
morning  8:30 AM IST: the Kite login link alert
market   every 5 minutes, 9:15-15:35 IST: new fills booked (saved in DynamoDB) with a check-in alert, holdings
         from before the app adopted, and alerts when a management call asks to change the stop-loss, book or exit.
         From 3:10 PM, one reminder to buy near the close what the day price didn't fill (app/picks/timing.py)
growth   every 30 minutes, 8:25 AM to 11:55 PM IST, every day: exchange filings of the Radar, the Multibagger list and held stocks,
         and the results behind their company checks (app/growth, app/picks/company.py)
filings  every 5 minutes, 8 AM to midnight IST, every day: keeps the links of the results and shareholding files on NSE, and reads
         those of the stocks on the lists (app/growth/filings.py)
backtest every 20 minutes, 7:00-9:40 PM IST: works out past calls for the Test tab; quits at once when up to date
The evening, morning, market and growth runs end by sending new alerts to Telegram and web push (app/notify/dispatch.py), once each.
"""
import logging

from mangum import Mangum

from app.main import app

logging.getLogger().setLevel(logging.INFO)
OVERVIEW_RESERVE_S = 30
api = Mangum(app, lifespan="off")


def evening(event, context):
    from app.backtest.store import get_bundle_store
    from app.cloud.candles import get_candle_store
    from app.cloud.store import get_store
    from app.jobs.evening import EveningJob

    import time

    from app.jobs.evening import RESERVE_S

    store = get_store()
    # stop starting downloads RESERVE_S before the Lambda limit, so the scan is still saved ("partial": true)
    left = context.get_remaining_time_in_millis() / 1000 if context else None
    end = time.monotonic() + left if left else None
    deadline = max(end - RESERVE_S, time.monotonic() + 30) if end else None
    result = EveningJob(store, get_candle_store(), deadline=deadline, bundles=get_bundle_store(), held=_held, orders=_orders).run(
        refresh_universe=bool((event or {}).get("refresh_universe")))
    result["multibagger"] = _growth_prices(store)
    result["sell_alerts"] = _sell_alerts(store)
    result["kite_alerts"] = _sync_kite_alerts(store)
    result["delivered"] = _deliver(store)
    result["overview"] = _overview(store, end - OVERVIEW_RESERVE_S if end else None)
    logging.info("evening scan: %s", result)
    return result


def _overview(store, deadline: float | None) -> dict | str:
    """The Dashboard tab, last: the alerts are already out."""
    from app.backtest.store import get_bundle_store
    from app.cloud.candles import get_candle_store
    from app.data import upstox
    from app.market import overview

    try:
        isins = [c["isin"] for c in (store.universe() or {}).get("candidates", [])]
        return overview.run(isins, get_candle_store(), get_bundle_store(), vix=lambda: upstox.fetch(overview.VIX_UPSTOX, "1d"), deadline=deadline)
    except Exception as e:  # yesterday's stays on screen
        logging.exception("market overview failed")
        return f"failed: {e}"


def _orders(rows: list[dict], live: dict[str, float] | None = None) -> list:
    """The buys with their share counts, from the real Kite balance."""
    from datetime import datetime, timezone

    from app.api.deps import account, fresh_gate
    from app.calls.sizing import read_balance
    from app.cloud.store import get_store
    from app.picks import company, orders

    bal = read_balance(account())
    return orders.plan(rows, fresh_gate(), bal, datetime.now(timezone.utc), company.account(get_store(), bal.equity if bal else None), live)


def _held(unread: list[str] | None = []) -> list[str] | None:
    from app.api.deps import fresh_gate

    try:
        return [p.symbol for p in fresh_gate().positions()]
    except Exception:  # the scan goes on without them; the next evening tries again
        logging.exception("open trades could not be read")
        return unread


def _radar(store) -> list[str]:
    """Stocks whose filings are watched because they are bought or about to be."""
    from app.picks.company import Answers
    from app.picks.rules import sort_out

    try:
        return [r["symbol"] for r in sort_out(store.latest_scan()[1], Answers(store)) if r.get("pick") and r["list"] in ("radar", "opportunity")]
    except Exception:  # the other stocks' news still counts
        logging.exception("the Radar could not be read")
        return []


def _new_buys(store, now) -> int | str:
    """A check answered since the evening scan can turn a stock into a buy for the next session."""
    from app.picks.announce import announce, in_time
    from app.picks.company import Answers
    from app.picks.rules import sort_out

    try:
        head, rows = store.latest_scan()
        if not head or not in_time(head["as_of"], now):
            return 0
        held = _held(unread=None)
        return len(announce(store, sort_out(rows, Answers(store)), head["as_of"], _orders, set(held or []))["go"])
    except Exception as e:
        logging.exception("the buys could not be worked out again")
        return f"failed: {e}"


def _closing(store, now) -> int | str:
    """The day price wasn't reached: say to buy near the close, while there is time."""
    from app.api.cloud_routes import quotes
    from app.calls.breakout import next_session
    from app.market_calendar import IST, is_open
    from app.picks.announce import closing
    from app.picks.company import Answers
    from app.picks.orders import is_buy
    from app.picks.rules import sort_out
    from app.picks.timing import CLOSING

    from datetime import date

    t = now.astimezone(IST)
    if t.time() < CLOSING or not is_open(now):
        return 0
    try:
        head, rows = store.latest_scan()
        if not head or next_session(date.fromisoformat(head["as_of"])) != t.date():
            return 0
        rows, live = sort_out(rows, Answers(store)), {}
        called = [r["symbol"] for r in rows if is_buy(r)]
        if not called:
            return 0
        try:
            live = {q["symbol"]: q["ltp"] for q in quotes(",".join(called), store)["quotes"]}
        except Exception:  # the reminder counts more than an exact share count
            logging.exception("no live prices for the closing reminder")
        return closing(store, _orders(rows, live))
    except Exception as e:  # tried again five minutes later
        logging.exception("the closing reminder failed")
        return f"failed: {e}"


def _growth_prices(store) -> dict | str:
    """The evening price check of the Multibagger list (app/growth/daily.py)."""
    from app.api.deps import data_provider
    from app.growth import daily

    try:
        return daily.run(store, lambda s: data_provider().history(s, "1d", 250), _held())
    except Exception as e:  # never in the way of the scan's own alerts
        logging.exception("multibagger price check failed")
        return f"failed: {e}"


def filings(event, context):
    from app.cloud.store import get_store
    from app.growth import filings, reports
    from app.picks import pledges

    store = get_store()
    result = {"collected": filings.collect(store), **filings.read(store)}
    try:
        result["reports"] = reports.read(store)
    except Exception as e:  # what the filings said still goes out
        logging.exception("yearly reports failed")
        result["reports"] = f"failed: {e}"
    try:
        result["pledges"] = pledges.refresh(store, seconds_left=(lambda: context.get_remaining_time_in_millis() / 1000) if context else None)
    except Exception as e:
        logging.exception("pledges failed")
        result["pledges"] = f"failed: {e}"
    if result["changed"]:
        result["delivered"] = _deliver(store)
    logging.info("filings: %s", result)
    return result


def growth(event, context):
    import time
    from datetime import datetime, timezone

    from app.cloud.store import get_store
    from app.growth import book, news
    from app.growth.screen import Screen, Stop
    from app.picks import company

    now, store = datetime.now(timezone.utc), get_store()
    left = context.get_remaining_time_in_millis() / 1000 if context else None
    result = {}
    try:  # the news first: nothing below may hold it up
        result["news"] = news.read(store, _held(), now, watched=_radar(store))
    except Exception as e:
        logging.exception("company news failed")
        result["news"] = f"failed: {e}"
    result["delivered"] = _deliver(store)
    screen = Screen(store, now, deadline=time.monotonic() + left - 60 if left else None)
    try:
        result["results_read"] = screen.refresh(held=_held(unread=None))
        result["picks"] = company.refresh(store, store.latest_scan()[1], screen.quiet_get, now)
    except Stop as e:
        result["picks"] = {"note": str(e), "left": 1}
    result["new_buys"] = _new_buys(store, now)
    figures = book.by_symbol(store, book.FIGURES)
    result["list"] = [{"symbol": r["symbol"], "stage": r["stage"], **{k: (figures.get(r["symbol"]) or {}).get(k) for k in ("passed", "year", "quarter", "quarters_given", "sales_growth", "quarter_sales", "quarter_profit")}}
                      for r in book.listed(store) if r["stage"] != "dropped"]
    result["partial"] = bool(result["picks"].get("left") and result["picks"].get("note", "").startswith("continues"))
    result["delivered_after"] = _deliver(store)
    logging.info("companies: %s", result)
    return result


def _sell_alerts(store) -> int | str:
    """The sell rule is met at the close: say so tonight, so the sale is ready for the next open."""
    from app.api.deps import desk
    from app.kite.watch import management_alerts

    try:
        return management_alerts(store, desk().evening_calls())
    except Exception as e:  # the market job sends them the next morning
        logging.exception("sell alerts failed")
        return f"failed: {e}"


def _deliver(store) -> dict:
    from app.config import settings
    from app.notify.dispatch import deliver_pending

    return deliver_pending(store, settings.ui_origin)


def _sync_kite_alerts(store) -> dict | str:
    from app.cloud.secrets import MissingSecret
    from app.kite import session, watch
    from app.kite.client import KiteError

    try:
        _, rows = store.latest_scan()
        return session.guarded(store, lambda k: watch.sync_price_alerts(store, k, rows))
    except (session.NotLoggedIn, MissingSecret, KiteError) as e:
        return f"skipped: {e}"


def morning(event, context):
    from datetime import datetime

    from app.cloud.store import get_store
    from app.config import settings
    from app.kite import watch

    from app.market_calendar import is_trading_day

    today = datetime.now(watch.IST).date()
    if not is_trading_day(today):
        return {"skipped": "market closed today"}
    store = get_store()
    watch.morning(store, settings.ui_origin, today)
    return {"delivered": _deliver(store)}


def market(event, context):
    from datetime import datetime, timezone

    from app.api.deps import desk
    from app.cloud.secrets import MissingSecret
    from app.cloud.store import get_store
    from app.kite import session, watch
    from app.kite.client import KiteError

    now = datetime.now(timezone.utc)
    if not watch.in_market_hours(now):
        return {"skipped": "outside market hours"}
    store = get_store()
    if session.current(store) is None:
        result = {"skipped": "no Kite login today"}
    else:
        try:
            result = watch.poll(store, desk(), now)
        except (MissingSecret, KiteError) as e:
            result = {"skipped": str(e)}
        try:  # a buy-zone alert that fired is deleted on Kite, not left there disabled
            result["kite_alerts_cleared"] = session.guarded(store, watch.clear_triggered_alerts)
        except Exception as e:  # housekeeping never stops the fill and stop-loss checks
            logging.warning("clearing fired Kite alerts failed: %s", e)
    result["closing"] = _closing(store, now)
    result["delivered"] = _deliver(store)
    logging.info("market poll: %s", result)
    return result


def _self_invoke(name: str, deadline: float):
    """(call this function with an event and wait for its result, how many at a time). At most half of the account's
    parallel Lambdas, so the app and the other jobs always have room."""
    import json
    import time

    import boto3
    from botocore.config import Config

    client = boto3.client("lambda", config=Config(read_timeout=900, retries={"max_attempts": 0}, max_pool_connections=20))
    limit = client.get_account_settings()["AccountLimit"]["ConcurrentExecutions"]

    def invoke(event: dict) -> dict:
        while True:
            try:
                r = client.invoke(FunctionName=name, Payload=json.dumps(event))
                break
            except client.exceptions.TooManyRequestsException:
                if time.monotonic() > deadline - 180:
                    raise
                time.sleep(5)
        body = json.loads(r["Payload"].read())
        if r.get("FunctionError"):
            raise RuntimeError(str(body.get("errorMessage", body)))
        return body

    from app.jobs.backtest import PARTS

    return invoke, max(1, min(PARTS, limit // 2))


def backtest(event, context):
    import time

    from app.backtest.store import get_bundle_store
    from app.cloud.candles import get_candle_store
    from app.cloud.store import get_store
    from app.data import nse_eod, upstox
    from app.jobs.backtest import run, run_lab, run_part, upstox_history

    left = context.get_remaining_time_in_millis() / 1000 if context else None
    if event and "lab" in event:  # the combinations for one index
        return run_lab(event, get_bundle_store())
    if event and "part" in event:  # one share of the stocks, called by the run below
        left = min(x for x in (left, event.get("seconds")) if x is not None)
        return run_part(event, get_candle_store(), get_bundle_store(), time.monotonic() + left, upstox_history)
    deadline = time.monotonic() + left if left else None
    invoke, parallel = _self_invoke(context.function_name, deadline) if context else (None, 1)
    result = run(get_store(), get_candle_store(), get_bundle_store(), deadline=deadline, invoke=invoke, parallel=parallel,
                 long_history=upstox_history, delivery=nse_eod.fetch_delivery, index_closes=nse_eod.fetch_index_closes, fundamentals=upstox.fundamentals, shares=nse_eod.fetch_share_counts)
    logging.info("backtest signals: %s", result)
    return result
