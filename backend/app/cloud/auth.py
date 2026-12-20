"""Only people who logged in through Cloudflare Access reach the API.

The UI calls same-origin /api on algo-trading-ui.pages.dev, which sits behind Cloudflare Access. The Pages Function
forwards each call to the Lambda function URL together with the viewer's Access token (the Cf-Access-Jwt-Assertion
header). This middleware checks that token on every request:
  - signed by the team's Access keys (https://<team>.cloudflareaccess.com/cdn-cgi/access/certs), RS256
  - issued by that team, for this Access application (audience tag), not expired
  - for one of the allowed emails
Anything else gets 401/403, so the function URL is useless to anyone who finds it. When require_auth is on but the
check isn't configured, every request is refused (fail closed) rather than served openly.
"""
from __future__ import annotations

from functools import lru_cache

import jwt
from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.config import Settings

HEADER = "cf-access-jwt-assertion"
COOKIE = "CF_Authorization"


def _split(v: str) -> list[str]:
    return [x.strip() for x in v.split(",") if x.strip()]


@lru_cache(maxsize=4)
def _jwks(team_domain: str) -> jwt.PyJWKClient:
    return jwt.PyJWKClient(f"https://{team_domain}/cdn-cgi/access/certs", cache_keys=True, lifespan=3600)


def verify(token: str, s: Settings, key=None) -> dict:
    """Return the token's claims, or raise jwt.PyJWTError / PermissionError. `key` is for tests."""
    team = s.access_team_domain.strip().removeprefix("https://").rstrip("/")
    if key is None:
        key = _jwks(team).get_signing_key_from_jwt(token).key
    claims = jwt.decode(token, key, algorithms=["RS256"], audience=_split(s.access_aud), issuer=f"https://{team}",
                        options={"require": ["exp", "iat", "aud", "iss"]})
    allowed = {e.lower() for e in _split(s.access_emails)}
    if (claims.get("email") or "").lower() not in allowed:
        raise PermissionError("This email is not allowed")
    return claims


class AccessAuthMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, settings: Settings, key=None) -> None:
        super().__init__(app)
        self.s, self.key = settings, key

    async def dispatch(self, request: Request, call_next):
        if not self.s.require_auth or request.method == "OPTIONS":
            return await call_next(request)
        if not (self.s.access_team_domain and self.s.access_aud and self.s.access_emails):
            return JSONResponse({"detail": "API login check is not configured, so every request is refused."}, status_code=503)
        token = request.headers.get(HEADER) or request.cookies.get(COOKIE)
        if not token:
            return JSONResponse({"detail": "Not logged in through Cloudflare Access."}, status_code=401)
        try:
            request.state.user = verify(token, self.s, self.key).get("email")
        except PermissionError as e:
            return JSONResponse({"detail": str(e)}, status_code=403)
        except jwt.PyJWTError:
            return JSONResponse({"detail": "Cloudflare Access login is invalid or expired. Reload the page."}, status_code=401)
        return await call_next(request)
