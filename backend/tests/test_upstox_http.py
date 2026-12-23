"""Upstox requests carry a User-Agent and a token, and a refusal says which of the two is missing."""
import io
from datetime import date
import urllib.error

import pytest

from app.data import upstox


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_request_sends_user_agent_and_token(monkeypatch):
    seen = {}

    def fake_open(req, timeout):
        seen.update({k.lower(): v for k, v in req.header_items()})
        return _Resp(b'{"status": "success", "data": {}}')

    monkeypatch.setattr(upstox, "secret", lambda *a, **k: " tok123 \n")
    monkeypatch.setattr(upstox.urllib.request, "urlopen", fake_open)
    upstox._get("https://api.upstox.com/v3/x", 5)
    assert seen["authorization"] == "Bearer tok123"
    assert "python-urllib" not in seen["user-agent"].lower()


@pytest.mark.parametrize("tok,expect", [(None, "no Upstox token in AWS"), ("t", "refused the saved token")])
def test_refusal_says_whether_a_token_was_sent(monkeypatch, tok, expect):
    def fake_open(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", {}, io.BytesIO(b"<html>Access denied</html>"))

    monkeypatch.setattr(upstox, "secret", lambda *a, **k: tok)
    monkeypatch.setattr(upstox.urllib.request, "urlopen", fake_open)
    with pytest.raises(upstox.UpstoxError) as e:
        upstox._get("https://api.upstox.com/v3/x", 5)
    assert expect in str(e.value) and "Access denied" in str(e.value)


def test_fetch_adds_todays_bars_from_the_intraday_endpoint(monkeypatch):
    from datetime import datetime

    today = datetime.now(upstox.IST).date()
    urls = []

    def fake_get(url, timeout):
        urls.append(url)
        if "/intraday/" in url:
            return {"status": "success", "data": {"candles": [[f"{today}T09:15:00+05:30", 1, 2, 0.5, 1.5, 10, 0]]}}
        return {"status": "success", "data": {"candles": [["2026-01-02T09:15:00+05:30", 1, 2, 0.5, 1.5, 10, 0]]}}

    monkeypatch.setattr(upstox, "_get", fake_get)
    bars = upstox.fetch("NSE_EQ|INE002A01018", "1h", "5d", today=today)
    assert [b.ts.date().isoformat() for b in bars] == ["2026-01-02", today.isoformat()]
    assert any("/intraday/NSE_EQ%7CINE002A01018/hours/1" in u for u in urls)
    urls.clear()
    upstox.fetch("NSE_EQ|INE002A01018", "1h", "5d", today=date(2026, 1, 5))  # a past end date: history only
    assert not any("/intraday/" in u for u in urls)
