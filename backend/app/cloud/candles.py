"""OHLCV candles as Parquet files: on S3 in the cloud, in memory for tests and local runs.

One file per stock and interval, keyed by ISIN so a rename never mixes two stocks' history:
  s3://<bucket>/candles/1d/INE002A01018.parquet   daily bars (Weekly / Monthly are built from them)
  s3://<bucket>/candles/1h/INE002A01018.parquet   1h bars from Upstox (4H is built from them)
Columns: ts (epoch seconds, UTC, bar start), open, high, low, close (DOUBLE), volume (BIGINT), sorted by ts.

DuckDB writes and reads the files (no pandas / pyarrow, so the Lambda stays small). For backtests the same files can
be queried in bulk, e.g. duckdb: SELECT * FROM 'candles/1d/*.parquet' after syncing the bucket locally.
"""
from __future__ import annotations

import csv
import os
import tempfile
import time
from abc import ABC, abstractmethod
from collections import OrderedDict
from datetime import datetime, time as clock, timedelta, timezone
from functools import lru_cache

from app.core.models import Candle

IST = timezone(timedelta(hours=5, minutes=30))
CACHE_SECONDS = 600
# Series kept in memory per warm Lambda. Unbounded, the evening job held every stock's 1h + 1d bars at once
# (~1M Candle objects for 376 stocks) and ran out of its 1 GB once Upstox 1h data started to load.
CACHE_MAX_SERIES = 64
COLUMNS = "{'ts': 'BIGINT', 'open': 'DOUBLE', 'high': 'DOUBLE', 'low': 'DOUBLE', 'close': 'DOUBLE', 'volume': 'BIGINT'}"


def one_a_day(candles: list[Candle]) -> list[Candle]:
    """Daily bars start at 9:15 IST. Files saved before 24 Dec 2026 also hold Upstox's own midnight stamps, which stood beside
    NSE's bar of the same day and doubled it. The midnight bar wins: Upstox adjusts for splits and bonuses, NSE's files don't."""
    midnight = {}
    for c in candles:
        at = c.ts.astimezone(IST)
        if at.hour == at.minute == 0:
            midnight[at.replace(hour=9, minute=15).astimezone(timezone.utc)] = c
    if not midnight:
        return candles
    rest = [c for c in candles if c.ts not in midnight and c.ts.astimezone(IST).time() != clock(0, 0)]
    return sorted([*rest, *(c.model_copy(update={"ts": ts}) for ts, c in midnight.items())], key=lambda c: c.ts)


def is_daily(interval: str) -> bool:
    return interval.split("-")[0] == "1d"  # also the longer history of the Test tab, "1d-3y"


def merge_candles(old: list[Candle], new: list[Candle]) -> list[Candle]:
    """Union by timestamp; a bar in `new` replaces the stored bar with the same start time."""
    by_ts = {c.ts: c for c in old}
    by_ts.update({c.ts: c for c in new})
    return [by_ts[t] for t in sorted(by_ts)]


def to_parquet(candles: list[Candle], path: str) -> None:
    import duckdb

    with tempfile.NamedTemporaryFile("w", suffix=".csv", newline="", delete=False) as f:
        csv.writer(f).writerows([int(c.ts.timestamp()), c.open, c.high, c.low, c.close, c.volume] for c in candles)
        tmp = f.name
    try:
        con = duckdb.connect()
        con.execute(f"COPY (SELECT * FROM read_csv('{tmp}', header=false, columns={COLUMNS}) ORDER BY ts) "
                    f"TO '{path}' (FORMAT parquet, COMPRESSION zstd)")
        con.close()
    finally:
        os.unlink(tmp)


def from_parquet(path: str) -> list[Candle]:
    import duckdb

    con = duckdb.connect()
    rows = con.execute("SELECT ts, open, high, low, close, volume FROM read_parquet(?) ORDER BY ts", [path]).fetchall()
    con.close()
    return [Candle(ts=datetime.fromtimestamp(t, timezone.utc), open=o, high=h, low=lo, close=c, volume=int(v))
            for t, o, h, lo, c, v in rows]


class CandleStore(ABC):
    @abstractmethod
    def load(self, key: str, interval: str) -> list[Candle]: ...

    @abstractmethod
    def _write(self, key: str, interval: str, candles: list[Candle]) -> None: ...

    def save(self, key: str, interval: str, candles: list[Candle], replace: bool = False) -> list[Candle]:
        """Merge new bars into the stored series (or replace it, e.g. after a split refetch). Returns the result."""
        candles = one_a_day(candles) if is_daily(interval) else candles
        merged = sorted(candles, key=lambda c: c.ts) if replace else merge_candles(self.load(key, interval), candles)
        self._write(key, interval, merged)
        return merged


class MemoryCandleStore(CandleStore):
    def __init__(self) -> None:
        self.data: dict[tuple[str, str], list[Candle]] = {}

    def load(self, key: str, interval: str) -> list[Candle]:
        out = self.data.get((key, interval), [])
        return list(one_a_day(out) if is_daily(interval) else out)

    def _write(self, key: str, interval: str, candles: list[Candle]) -> None:
        self.data[(key, interval)] = list(candles)


class S3CandleStore(CandleStore):
    def __init__(self, bucket: str, prefix: str = "candles", client=None) -> None:
        import boto3

        self.bucket, self.prefix = bucket, prefix.strip("/")
        self.s3 = client or boto3.client("s3")
        # Per warm Lambda. The evening job writes from another function, so API reads re-check S3 after CACHE_SECONDS.
        self._cache: OrderedDict[tuple[str, str], tuple[float, list[Candle]]] = OrderedDict()

    def _remember(self, k: tuple[str, str], candles: list[Candle]) -> None:
        self._cache[k] = (time.monotonic(), candles)
        self._cache.move_to_end(k)
        while len(self._cache) > CACHE_MAX_SERIES:
            self._cache.popitem(last=False)

    def _key(self, key: str, interval: str) -> str:
        return f"{self.prefix}/{interval}/{key}.parquet"

    def load(self, key: str, interval: str) -> list[Candle]:
        hit = self._cache.get((key, interval))
        if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
            self._cache.move_to_end((key, interval))
            return list(hit[1])
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "c.parquet")
            try:
                self.s3.download_file(self.bucket, self._key(key, interval), path)
            except Exception as e:  # botocore ClientError 404 / NoSuchKey: nothing stored yet
                if "404" in str(e) or "NoSuchKey" in str(e) or "Not Found" in str(e):
                    return []
                raise
            out = from_parquet(path)
        out = one_a_day(out) if is_daily(interval) else out
        self._remember((key, interval), out)
        return list(out)

    def _write(self, key: str, interval: str, candles: list[Candle]) -> None:
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "c.parquet")
            to_parquet(candles, path)
            self.s3.upload_file(path, self.bucket, self._key(key, interval))
        self._remember((key, interval), list(candles))


@lru_cache
def get_candle_store() -> CandleStore:
    bucket = os.environ.get("ALGO_CANDLES_BUCKET")
    return S3CandleStore(bucket) if bucket else MemoryCandleStore()
