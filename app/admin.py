"""Admin key for every write action of the site.

The key (ADMIN_KEY in .env) is typed once; the browser then keeps a signed cookie.
No new dependency: the signature is an HMAC with the key itself, so changing the key
logs everyone out. Without ADMIN_KEY, writing is disabled.

Forms also carry a token derived from the cookie, and the cookie is SameSite=Strict,
so another site cannot make the browser write on our behalf.
"""

import hashlib
import hmac
import secrets
import threading
import time
from collections import deque

from fastapi import Request
from fastapi.responses import Response

COOKIE = "admin"
SESSION_SECONDS = 30 * 24 * 3600
MAX_FAILURES = 5
FAILURE_WINDOW_SECONDS = 15 * 60


def _sign(key: str, message: str) -> str:
    return hmac.new(key.encode(), message.encode(), hashlib.sha256).hexdigest()


def make_cookie(key: str, now: float | None = None) -> str:
    expires = int((now or time.time()) + SESSION_SECONDS)
    nonce = secrets.token_hex(8)
    return f"{expires}.{nonce}.{_sign(key, f'session:{expires}:{nonce}')}"


def cookie_is_valid(key: str, value: str | None, now: float | None = None) -> bool:
    if not key or not value:
        return False
    try:
        expires_text, nonce, signature = value.split(".")
        expires = int(expires_text)
    except ValueError:
        return False
    if expires < (now or time.time()):
        return False
    return hmac.compare_digest(signature, _sign(key, f"session:{expires}:{nonce}"))


def key_matches(key: str, candidate: str) -> bool:
    return bool(key) and hmac.compare_digest(key.encode(), candidate.encode())


def csrf_token(key: str, cookie: str) -> str:
    return _sign(key, f"csrf:{cookie}")


class LoginLimiter:
    """After MAX_FAILURES wrong keys within the window, refuse every attempt until it passes."""

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._failures: deque[float] = deque()
        self._lock = threading.Lock()

    def _trim(self) -> None:
        cutoff = self._clock() - FAILURE_WINDOW_SECONDS
        while self._failures and self._failures[0] < cutoff:
            self._failures.popleft()

    def blocked(self) -> bool:
        with self._lock:
            self._trim()
            return len(self._failures) >= MAX_FAILURES

    def failed(self) -> None:
        with self._lock:
            self._failures.append(self._clock())


class AdminAuth:
    def __init__(self, key: str, secure_cookie: bool, public_origin: str | None = None):
        self.key = key
        self.secure_cookie = secure_cookie
        # Public address (https://site) when TLS ends at a proxy and the app itself sees http.
        self.public_origin = public_origin
        self.limiter = LoginLimiter()

    @property
    def enabled(self) -> bool:
        return bool(self.key)

    def is_admin(self, request: Request) -> bool:
        return cookie_is_valid(self.key, request.cookies.get(COOKIE))

    def csrf_for(self, request: Request) -> str:
        cookie = request.cookies.get(COOKIE)
        return csrf_token(self.key, cookie) if self.is_admin(request) else ""

    def may_write(self, request: Request, token: str) -> bool:
        """Valid session, matching form token, and (when the browser says) a same-origin request."""
        if not self.is_admin(request) or not token:
            return False
        if not hmac.compare_digest(token, self.csrf_for(request)):
            return False
        origin = request.headers.get("origin")
        if origin and origin not in (f"{request.url.scheme}://{request.url.netloc}", self.public_origin):
            return False
        return True

    def login(self, response: Response) -> None:
        response.set_cookie(
            COOKIE, make_cookie(self.key), max_age=SESSION_SECONDS, httponly=True,
            samesite="strict", secure=self.secure_cookie, path="/",
        )

    def logout(self, response: Response) -> None:
        response.delete_cookie(COOKIE, path="/", httponly=True, samesite="strict", secure=self.secure_cookie)
