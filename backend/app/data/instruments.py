"""Daily instrument masters from Kite and Upstox, joined on ISIN so a rename or series change can never point one
stock's data, alert or order view at another.

- Upstox (https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz) carries the ISIN itself; its
  instrument_key looks like "NSE_EQ|INE002A01018".
- Kite (https://api.kite.trade/instruments/NSE) has tradingsymbol + instrument_token but no ISIN column. On NSE cash
  the Kite tradingsymbol is the NSE symbol, so it is matched to an ISIN through that day's bhavcopy (symbol -> ISIN).
"""
from __future__ import annotations

import csv
import gzip
import io
import json
import urllib.error
import urllib.request

UPSTOX_URL = "https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz"
KITE_URL = "https://api.kite.trade/instruments/NSE"
UA = "algo-trading-platform/1.0"


class InstrumentError(RuntimeError):
    pass


def _get(url: str, headers: dict | None = None) -> bytes:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
        with urllib.request.urlopen(req, timeout=60) as res:
            data = res.read()
    except (urllib.error.URLError, TimeoutError) as e:
        raise InstrumentError(f"{url}: {e}")
    return gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data


def parse_upstox(raw: bytes) -> dict[str, dict]:
    """ISIN -> {"upstox_key", "upstox_symbol"} for NSE cash equities."""
    out: dict[str, dict] = {}
    for r in json.loads(raw):
        if r.get("segment") == "NSE_EQ" and r.get("isin") and r.get("instrument_type") in ("EQ", "BE", None):
            out[r["isin"]] = {"upstox_key": r.get("instrument_key"), "upstox_symbol": r.get("trading_symbol")}
    return out


def parse_kite(raw: bytes) -> dict[str, dict]:
    """tradingsymbol -> {"kite_token", "kite_symbol"} for NSE cash equities."""
    out: dict[str, dict] = {}
    for r in csv.DictReader(io.StringIO(raw.decode("utf-8", "replace"))):
        if r.get("segment") == "NSE" and r.get("instrument_type") == "EQ":
            out[r["tradingsymbol"]] = {"kite_token": int(r["instrument_token"]), "kite_symbol": r["tradingsymbol"]}
    return out


def fetch_upstox() -> dict[str, dict]:
    return parse_upstox(_get(UPSTOX_URL))


def fetch_kite() -> dict[str, dict]:
    return parse_kite(_get(KITE_URL, {"X-Kite-Version": "3"}))


def join_on_isin(symbol_to_isin: dict[str, str], kite: dict[str, dict], upstox: dict[str, dict]) -> dict[str, dict]:
    """ISIN -> merged ids. Kite rows join through the NSE symbol -> ISIN map from the bhavcopy / index list."""
    out: dict[str, dict] = {isin: dict(v) for isin, v in upstox.items()}
    for sym, k in kite.items():
        isin = symbol_to_isin.get(sym)
        if isin:
            out.setdefault(isin, {}).update(k)
    return out
