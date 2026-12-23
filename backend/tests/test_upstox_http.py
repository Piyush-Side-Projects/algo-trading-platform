"""Upstox requests carry a User-Agent and a token, and a refusal says which of the two is missing."""
import io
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
