"""Secrets from AWS SSM Parameter Store (SecureString, standard tier: free). Never in the repo, GitHub or the UI.

Parameters live under ALGO_SSM_PREFIX (Terraform sets "/algo-trading/"), e.g.
  /algo-trading/kite/api_key       Kite Connect app API key
  /algo-trading/kite/api_secret    Kite Connect app API secret
  /algo-trading/telegram/bot_token Telegram bot token
  /algo-trading/upstox/access_token Upstox Analytics Token (prices and 4H candles)
For local runs, an environment variable with the path upper-cased and "/" -> "_" wins, e.g. ALGO_KITE_API_KEY.
"""
from __future__ import annotations

import os
import time

CACHE_SECONDS = 300
_cache: dict[str, tuple[float, str | None]] = {}


class MissingSecret(RuntimeError):
    pass


def secret(name: str, required: bool = True) -> str | None:
    """name like "kite/api_key"."""
    env = "ALGO_" + name.upper().replace("/", "_")
    if os.environ.get(env):
        return os.environ[env]
    prefix = os.environ.get("ALGO_SSM_PREFIX")
    value = None
    if prefix:
        hit = _cache.get(name)
        if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
            value = hit[1]
        else:
            import boto3

            ssm = boto3.client("ssm")
            try:
                value = ssm.get_parameter(Name=prefix.rstrip("/") + "/" + name, WithDecryption=True)["Parameter"]["Value"]
            except ssm.exceptions.ParameterNotFound:
                value = None
            _cache[name] = (time.monotonic(), value)
    if required and not value:
        where = f"SSM parameter {prefix.rstrip('/')}/{name}" if prefix else f"environment variable {env}"
        raise MissingSecret(f"{name} is not set: add it as {where}")
    return value




def put_secret(name: str, value: str) -> None:
    """Create a SecureString (used once, for keys the app generates itself, e.g. the web-push VAPID key)."""
    prefix = os.environ.get("ALGO_SSM_PREFIX")
    if not prefix:
        os.environ["ALGO_" + name.upper().replace("/", "_")] = value  # local runs: process memory only
        return
    import boto3

    boto3.client("ssm").put_parameter(Name=prefix.rstrip("/") + "/" + name, Value=value, Type="SecureString",
                                      Tier="Standard", Overwrite=False)
    _cache[name] = (time.monotonic(), value)
