"""Web safety for the shared demo: response headers, a same-site check on forms, and limits on guessing.

- Headers: a content security policy (scripts only from this site), no framing, no MIME sniffing,
  a strict referrer policy, no camera, microphone or location, HSTS when served over HTTPS, and
  ``Cache-Control: no-store`` on pages for a signed-in owner so a shared phone's back button or
  cache does not show her records to the next person.
- Forms: a POST, PUT, PATCH or DELETE from another site is refused with 403. This is on top of the
  SameSite=Lax cookies, which already stop most browsers sending the sign-in cookie cross-site.
- Guessing: failed sign-ins, sign-ups and delete-account passwords are counted per address and per
  email in memory. Past the limit the form answers 429 until the window passes. The counts reset
  when the app restarts; enough for one small server, not for several.
"""

from __future__ import annotations

import time
from collections import defaultdict, deque
from typing import Awaitable, Callable
from urllib.parse import urlsplit

from fastapi import Request, Response

UNSAFE = frozenset({"POST", "PUT", "PATCH", "DELETE"})
CSP = "; ".join([
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
    "font-src 'self' https://fonts.gstatic.com",
    "img-src 'self' data:",
    "connect-src 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
    "base-uri 'none'",
    "object-src 'none'",
])
HEADERS = {
    "Content-Security-Policy": CSP,
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
    "Cross-Origin-Opener-Policy": "same-origin",
}
HSTS = "max-age=31536000"


def cross_site(request: Request) -> bool:
    """True when a browser says the request came from another site."""
    if request.headers.get("sec-fetch-site") == "cross-site":
        return True
    origin = request.headers.get("origin")
    if origin is None:
        return False  # older browsers and non-browser clients send none; SameSite cookies still apply
    host = request.headers.get("host", "")
    return origin == "null" or urlsplit(origin).netloc.lower() != host.lower()


def middleware(*, https: bool, session_cookie: str) -> Callable[[Request, Callable[[Request], Awaitable[Response]]], Awaitable[Response]]:
    async def guard(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        if request.method in UNSAFE and cross_site(request):
            resp: Response = Response("This form must be sent from UdyamiSaathi itself.", status_code=403,
                                      media_type="text/plain")
        else:
            resp = await call_next(request)
        for name, value in HEADERS.items():
            resp.headers.setdefault(name, value)
        if https:
            resp.headers.setdefault("Strict-Transport-Security", HSTS)
        if session_cookie in request.cookies and not request.url.path.startswith("/static/"):
            resp.headers.setdefault("Cache-Control", "no-store")
        return resp

    return guard


class Limiter:
    """At most ``limit`` failures per key in a sliding ``window`` of seconds."""

    def __init__(self, limit: int, window: float, clock: Callable[[], float] = time.monotonic) -> None:
        self.limit, self.window, self.clock = limit, window, clock
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def _recent(self, key: str) -> deque[float]:
        q, cutoff = self._hits[key], self.clock() - self.window
        while q and q[0] <= cutoff:
            q.popleft()
        if not q:
            del self._hits[key]
            return deque()
        return q

    def blocked(self, *keys: str) -> bool:
        return any(len(self._recent(k)) >= self.limit for k in keys if k)

    def fail(self, *keys: str) -> None:
        now = self.clock()
        for k in keys:
            if k:
                self._recent(k)
                self._hits[k].append(now)

    def clear(self, *keys: str) -> None:
        for k in keys:
            self._hits.pop(k, None)


def client_address(request: Request) -> str:
    """The caller's address; behind Caddy, uvicorn's --proxy-headers fills this from X-Forwarded-For."""
    return request.client.host if request.client else "unknown"
