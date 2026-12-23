"""Where the worked-out calls live: one gzipped JSON bundle on S3 beside the candles (in memory for tests and local
runs). "ready" is what the Test tab reads; "building" is the next one while the job is still working through the stocks,
so a change to the rules never leaves the tab empty."""
from __future__ import annotations

import gzip
import json
import os
import time
from functools import lru_cache

CACHE_SECONDS = 300


class BundleStore:
    def __init__(self) -> None:
        self.data: dict[str, bytes] = {}

    def _get(self, name: str) -> bytes | None:
        return self.data.get(name)

    def _put(self, name: str, raw: bytes) -> None:
        self.data[name] = raw

    def load(self, name: str) -> dict | None:
        raw = self._get(name)
        return json.loads(gzip.decompress(raw)) if raw else None

    def save(self, name: str, bundle: dict) -> None:
        self._put(name, gzip.compress(json.dumps(bundle, separators=(",", ":")).encode(), 5))


class S3BundleStore(BundleStore):
    def __init__(self, bucket: str, client=None) -> None:
        import boto3

        self.bucket, self.s3 = bucket, client or boto3.client("s3")
        self._cache: dict[str, tuple[float, dict | None]] = {}

    def _get(self, name: str) -> bytes | None:
        try:
            return self.s3.get_object(Bucket=self.bucket, Key=f"backtest/{name}.json.gz")["Body"].read()
        except Exception as e:  # botocore ClientError: nothing stored yet
            if "NoSuchKey" in str(e) or "404" in str(e):
                return None
            raise

    def _put(self, name: str, raw: bytes) -> None:
        self.s3.put_object(Bucket=self.bucket, Key=f"backtest/{name}.json.gz", Body=raw)
        self._cache.pop(name, None)

    def load(self, name: str) -> dict | None:
        """Per warm Lambda: the job writes from another function, so reads look again after CACHE_SECONDS."""
        hit = self._cache.get(name)
        if hit and hit[1] is not None and time.monotonic() - hit[0] < CACHE_SECONDS:
            return hit[1]
        out = super().load(name)
        self._cache[name] = (time.monotonic(), out)
        return out


@lru_cache
def get_bundle_store() -> BundleStore:
    bucket = os.environ.get("ALGO_CANDLES_BUCKET")
    return S3BundleStore(bucket) if bucket else BundleStore()
