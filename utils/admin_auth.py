"""Login for the sqladmin panel at /admin.

Adapted from full-code's utils/admin_auth.py. Differences for main:
- Credentials come from .env (ADMIN_USERNAME and ADMIN_PASSWORD_HASH), not from
  a user row, so no database is needed and nothing is hard-coded.
- The admin signs in with its own session key ("admin_authenticated"), so a
  normal user's session never opens /admin and an admin login never signs in
  as a user.
- sqladmin's own session middleware is not added; the app's SessionMiddleware
  already provides request.session, and a second one would overwrite it.
- If the credentials are not set, /admin is locked: login always fails.
"""
import hmac
import time
from typing import Union

from sqladmin.authentication import AuthenticationBackend
from starlette.requests import Request
from starlette.responses import Response

from db.models import pwd_context
from utils.rate_limit import client_ip
from utils.settings import admin_credentials

ADMIN_SESSION_KEY = "admin_authenticated"
_LOGIN_LIMIT = (5, 15 * 60)


class AdminAuth(AuthenticationBackend):
    def __init__(self) -> None:
        # No secret_key: see the module note about sqladmin's session middleware.
        self.middlewares = []

    async def login(self, request: Request) -> Union[Response, bool]:
        credentials = admin_credentials()
        if credentials is None:
            return False
        form = await request.form()
        username = form.get("username")
        password = form.get("password")
        if not isinstance(username, str) or not isinstance(password, str):
            return False
        # After 5 wrong tries from one address, that address waits 15 minutes.
        ip = client_ip(request)
        if _too_many_failures(ip):
            return False
        expected_user, password_hash = credentials
        user_ok = hmac.compare_digest(username.strip().encode("utf-8"), expected_user.encode("utf-8"))
        try:
            password_ok = bool(pwd_context.verify(password, password_hash))
        except ValueError:
            password_ok = False
        if not (user_ok and password_ok):
            _record_failure(ip)
            return False
        _failures.pop(ip, None)
        request.session[ADMIN_SESSION_KEY] = True
        return True

    async def logout(self, request: Request) -> bool:
        request.session.pop(ADMIN_SESSION_KEY, None)
        return True

    async def authenticate(self, request: Request) -> bool:
        if admin_credentials() is None:
            return False
        return request.session.get(ADMIN_SESSION_KEY) is True


# Failed admin logins per address, kept in memory: address -> (count, window start).
_failures: dict = {}


def _too_many_failures(ip: str) -> bool:
    limit, window = _LOGIN_LIMIT
    entry = _failures.get(ip)
    if entry is None:
        return False
    count, started = entry
    if time.monotonic() - started >= window:
        del _failures[ip]
        return False
    return count >= limit


def _record_failure(ip: str) -> None:
    now = time.monotonic()
    count, started = _failures.get(ip, (0, now))
    if now - started >= _LOGIN_LIMIT[1]:
        count, started = 0, now
    _failures[ip] = (count + 1, started)
