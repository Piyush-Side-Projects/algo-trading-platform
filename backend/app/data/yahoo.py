"""Yahoo Finance candles for NSE stocks (symbol + ".NS"), used for the 1h bars the 4H entry timeframe is built from,
and to backfill daily history the first time a stock is scanned.

Known limits, so callers flag the data instead of trusting it blindly:
- 1h (60m) bars only go back about 730 days; daily goes back decades.
- It is an unofficial endpoint: Yahoo can rate-limit, change it, or refuse requests from cloud servers.
  Every call can raise YahooError; the evening job then marks the series "stale" or "missing".
- Daily bars are split-adjusted (not dividend-adjusted), which suits structure analysis.
- NSE 60m bars start at 9:15 IST, so four of them make the 9:15-13:15 block and three the 13:15-15:30 block.
"""
from __future__ import annotations

import json
import math
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from app.core.models import Candle

BASE = "https://query1.finance.yahoo.com/v8/finance/chart/"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
INTERVALS = {"1h": "60m", "1d": "1d"}
MAX_RANGE = {"1h": "730d", "1d": "10y"}


class YahooError(RuntimeError):
    pass


def yahoo_symbol(symbol: str) -> str:
    return symbol if "." in symbol or symbol.startswith("^") else f"{symbol}.NS"


def parse_chart(payload: dict) -> list[Candle]:
    """Turn a v8 chart response into candles, skipping rows Yahoo left empty (it does that for halted bars)."""
    chart = payload.get("chart") or {}
    if chart.get("error"):
        raise YahooError(str(chart["error"].get("description") or chart["error"]))
    results = chart.get("result") or []
    if not results:
        raise YahooError("empty chart result")
    r = results[0]
    ts = r.get("timestamp") or []
    q = (r.get("indicators", {}).get("quote") or [{}])[0]
    out: list[Candle] = []
    for i, t in enumerate(ts):
        o, h, lo, c, v = (q.get(k, [None] * len(ts))[i] for k in ("open", "high", "low", "close", "volume"))
        if None in (o, h, lo, c) or any(isinstance(x, float) and math.isnan(x) for x in (o, h, lo, c)):
            continue
        out.append(Candle(ts=datetime.fromtimestamp(t, timezone.utc), open=round(o, 2), high=round(h, 2),
                          low=round(lo, 2), close=round(c, 2), volume=int(v or 0)))
    return out


def fetch(symbol: str, interval: str, rng: str | None = None, retries: int = 2, timeout: float = 15) -> list[Candle]:
    if interval not in INTERVALS:
        raise ValueError(f"Yahoo interval must be one of {list(INTERVALS)}")
    qs = urllib.parse.urlencode({"interval": INTERVALS[interval], "range": rng or MAX_RANGE[interval],
                                 "includePrePost": "false", "events": "div,splits"})
    url = f"{BASE}{urllib.parse.quote(yahoo_symbol(symbol))}?{qs}"
    last: Exception | None = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as res:
                return parse_chart(json.load(res))
        except YahooError:
            raise
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            last = e
            time.sleep(1.5 * (attempt + 1))
    raise YahooError(f"{symbol} {interval}: {last}")
