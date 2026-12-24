"""Upstox historical candles (v3), the evening job's source for 1h bars (4H is built from them) and for Daily history
backfills. It replaces Yahoo, which answers 429 to AWS servers.

- GET https://api.upstox.com/v3/historical-candle/{instrument_key}/{unit}/{interval}/{to_date}/{from_date}
  The instrument key is "NSE_EQ|<ISIN>" for stocks and "NSE_INDEX|Nifty 50" for the index.
- Auth: the Upstox Analytics Token (read-only, valid one year, made at account.upstox.com/developer/apps#analytics).
  GitHub secret UPSTOX_ACCESS_TOKEN -> SSM /algo-trading/upstox/access_token (deploy workflow) -> Bearer header.
  Without it Upstox answers AWS with 403.
- Live prices: GET /v3/market-quote/ltp?instrument_key=... for the app's price refresh.
- Today's bars: GET .../historical-candle/intraday/{instrument_key}/{unit}/{interval} (the historical endpoint adds
  them only around 7 AM the next day).
- Hourly bars go back to January 2022 and come at most one quarter per request, so longer ranges are split.
- Daily bars come stamped at midnight; they are moved to 9:15 IST, the start NSE's daily bars have here.
- Prices are adjusted for splits and bonuses (Upstox re-adjusts history after corporate actions).
- NSE hourly bars start at 9:15 IST, so four make the 9:15-13:15 block and three the 13:15-15:30 block.
- Limits: 50 requests a second, 500 a minute, 2,000 per 30 minutes. Calls are spaced to stay under the minute
  limit; the evening job stops asking after repeated failures.
"""
from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

from app.cloud.secrets import secret
from app.core.models import Candle
from app.data.nse_eod import day_start

API = "https://api.upstox.com/v3/"
BASE = API + "historical-candle/"
TOKEN_SECRET = "upstox/access_token"
UNITS = {"15m": ("minutes", 15), "1h": ("hours", 1), "1d": ("days", 1)}
CHUNK_DAYS = {"15m": 28, "1h": 88, "1d": 3600}  # a month for minutes, one quarter for hours, a decade for days
HOURLY_FROM = date(2022, 1, 1)
HOURLY_DAYS = 240  # full hourly load: about 8 months, enough for 300 4H bars in 3 requests (2,000 per 30 min cap)
LTP_KEYS = 250  # per call; Upstox allows 500, half of it keeps the address short
MIN_GAP_S = 0.13  # about 7 requests a second at most, under 500 a minute
RANGE_DAYS = {"5d": 7, "1mo": 35, "60d": 62}
IST = timezone(timedelta(hours=5, minutes=30))

_pace = threading.Lock()
_last = [0.0]


class UpstoxError(RuntimeError):
    pass


def stock_key(isin: str) -> str:
    return f"NSE_EQ|{isin}"


INDEX_KEYS = {"^NSEI": "NSE_INDEX|Nifty 50"}


def parse_candles(payload: dict) -> list[Candle]:
    """Upstox rows are [timestamp, open, high, low, close, volume, open_interest], newest first."""
    if payload.get("status") != "success":
        errs = payload.get("errors") or [{}]
        raise UpstoxError(str(errs[0].get("message") or payload))
    out = []
    for r in (payload.get("data") or {}).get("candles") or []:
        try:
            ts = datetime.fromisoformat(r[0])
            o, h, lo, c = (round(float(x), 2) for x in r[1:5])
        except (TypeError, ValueError, IndexError):
            continue
        out.append(Candle(ts=ts, open=o, high=h, low=lo, close=c, volume=int(r[5] or 0)))
    out.sort(key=lambda x: x.ts)
    return out


def _stamped(bars: list[Candle], interval: str) -> list[Candle]:
    """Upstox stamps a day at midnight, the rest of the app at the session open. Left as it is, a day read from both is there twice."""
    return bars if interval != "1d" else [c.model_copy(update={"ts": day_start(c.ts.astimezone(IST).date())}) for c in bars]


USER_AGENT = "Mozilla/5.0 (compatible; algo-trading-platform/1.0)"


def _get(url: str, timeout: float) -> dict:
    with _pace:  # space requests across threads
        wait = _last[0] + MIN_GAP_S - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last[0] = time.monotonic()
    # Without a User-Agent urllib sends "Python-urllib", which the Upstox edge answers with a bare 403.
    headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
    tok = secret(TOKEN_SECRET, required=False)
    if tok:
        headers["Authorization"] = f"Bearer {tok.strip()}"
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        raw = e.read() or b""
        try:
            body = json.loads(raw)
            msg = (body.get("errors") or [{}])[0].get("message") or ""
        except Exception:  # not Upstox's JSON: a gateway page; keep a short piece of it for the data issues note
            msg = " ".join(raw[:200].decode("utf-8", "replace").split())[:120]
        if e.code not in (401, 403):
            hint = ""
        elif not tok:
            hint = " (no Upstox token in AWS: set GitHub secret UPSTOX_ACCESS_TOKEN, then redeploy)"
        else:
            hint = " (Upstox refused the saved token: it may be expired or not an Analytics Token)"
        raise UpstoxError(f"HTTP Error {e.code}: {msg or e.reason}{hint}") from e
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
        raise UpstoxError(str(e)) from e


def fetch_range(key: str, interval: str, start: date, end: date, retries: int = 2, timeout: float = 20) -> list[Candle]:
    if interval not in UNITS:
        raise ValueError(f"Upstox interval must be one of {list(UNITS)}")
    unit, n = UNITS[interval]
    if interval == "1h":
        start = max(start, HOURLY_FROM)
    bars: dict[datetime, Candle] = {}
    hi = end
    while hi >= start:
        lo = max(start, hi - timedelta(days=CHUNK_DAYS[interval]))
        url = f"{BASE}{urllib.parse.quote(key, safe='')}/{unit}/{n}/{hi.isoformat()}/{lo.isoformat()}"
        for attempt in range(retries + 1):
            try:
                for c in _stamped(parse_candles(_get(url, timeout)), interval):
                    bars[c.ts] = c
                break
            except UpstoxError as e:
                if attempt == retries or "429" not in str(e) and "HTTP Error 5" not in str(e):
                    raise
                time.sleep(2 * (attempt + 1))
        hi = lo - timedelta(days=1)
    return [bars[k] for k in sorted(bars)]


def fetch(key: str, interval: str, rng: str | None = None, today: date | None = None) -> list[Candle]:
    """Candles for an instrument key. rng: "5d" / "1mo" / "60d" for recent bars, None for a full load
    (hourly about 8 months, daily about 4 years)."""
    end = today or datetime.now(IST).date()
    if rng:
        start = end - timedelta(days=RANGE_DAYS.get(rng, 7))
    else:
        start = end - timedelta(days=HOURLY_DAYS if interval == "1h" else 4 * 366)
    bars = fetch_range(key, interval, start, end)
    if end >= datetime.now(IST).date():
        # The historical endpoint only has today's bars from about 7 AM the next day, so the 6:30 PM scan saw 1h
        # bars ending a session behind the bhavcopy ("4H stale"). Today's bars come from the intraday endpoint.
        by_ts = {c.ts: c for c in bars}
        by_ts.update({c.ts: c for c in fetch_today(key, interval)})
        bars = [by_ts[k] for k in sorted(by_ts)]
    return bars


def fetch_today(key: str, interval: str, timeout: float = 20) -> list[Candle]:
    """The current session's bars (empty on a holiday or before the open)."""
    unit, n = UNITS[interval]
    return _stamped(parse_candles(_get(f"{BASE}intraday/{urllib.parse.quote(key, safe='')}/{unit}/{n}", timeout)), interval)


def ltp(keys: list[str], timeout: float = 10) -> dict[str, dict]:
    """Last traded price by instrument key: {key: {"ltp", "prev_close"}}. Needs the token."""
    out: dict[str, dict] = {}
    for i in range(0, len(keys), LTP_KEYS):
        q = urllib.parse.quote(",".join(keys[i:i + LTP_KEYS]), safe=",")
        payload = _get(f"{API}market-quote/ltp?instrument_key={q}", timeout)
        if payload.get("status") != "success":
            raise UpstoxError(str((payload.get("errors") or [{}])[0].get("message") or payload))
        for v in (payload.get("data") or {}).values():
            key = v.get("instrument_token")
            if key and v.get("last_price") is not None:
                out[key] = {"ltp": float(v["last_price"]), "prev_close": float(v["cp"]) if v.get("cp") else None}
    return out


def fundamentals(isin: str, what: str, timeout: float = 20, **params: str) -> object:
    """A company's results (free with the same token), rupees in crore: income-statement, cash-flow, key-ratios, share-holdings,
    profile. `what` is the last part of the address."""
    q = f"?{urllib.parse.urlencode(params)}" if params else ""
    payload = _get(f"https://api.upstox.com/v2/fundamentals/{isin}/{what}{q}", timeout)
    if payload.get("status") != "success":
        raise UpstoxError(str((payload.get("errors") or [{}])[0].get("message") or payload))
    return payload.get("data")
