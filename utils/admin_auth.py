import ipaddress
from typing import Optional, Union

from sqladmin.authentication import AuthenticationBackend
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp, Receive, Scope, Send

from db.models import SessionLocal, User
from utils.rate_limit import (
    LimitResult,
    client_ip,
    email_key,
    hit,
    ip_key,
    lock,
    rate_limited_response,
)
from utils.settings import ADMIN_ALLOWED_IPS, SECRET_KEY

_ADMIN_ATTEMPTS = 5
_ADMIN_WINDOW = 15 * 60
_ADMIN_LOCK = 15 * 60
_ACTION = "admin-login"


class AdminIPMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            path = scope.get("path") or ""
            if path == "/admin" or path.startswith("/admin/"):
                request = Request(scope)
                if not _ip_allowed(client_ip(request)):
                    response = Response(status_code=404)
                    await response(scope, receive, send)
                    return
        await self.app(scope, receive, send)


class AdminAuth(AuthenticationBackend):
    def __init__(self) -> None:
        super().__init__(secret_key=SECRET_KEY, max_age=30 * 60)

    async def login(self, request: Request) -> Union[Response, bool]:
        form = await request.form()
        username = form.get("username")
        password = form.get("password")
        if not isinstance(username, str) or not isinstance(password, str):
            return False
        email = username.strip()
        ip = client_ip(request)
        ip_key_value = ip_key(_ACTION, ip)
        email_key_value = email_key(_ACTION, email)
        ip_result = hit(ip_key_value, _ADMIN_ATTEMPTS, _ADMIN_WINDOW)
        email_result = hit(email_key_value, _ADMIN_ATTEMPTS, _ADMIN_WINDOW)
        retry_after = _lock_if_blocked(ip_result, ip_key_value)
        email_wait = _lock_if_blocked(email_result, email_key_value)
        if retry_after or email_wait:
            return rate_limited_response(max(retry_after, email_wait))
        user_id = _admin_user_id(email, password)
        if user_id is None:
            return False
        request.session["user_id"] = user_id
        return True

    async def logout(self, request: Request) -> bool:
        request.session.clear()
        return True

    async def authenticate(self, request: Request) -> bool:
        return request.session.get("user_id") is not None


def _lock_if_blocked(result: LimitResult, key: str) -> int:
    if result.allowed:
        return 0
    lock(key, _ADMIN_LOCK)
    return result.retry_after


def _admin_user_id(email: str, password: str) -> Optional[int]:
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.email == email).first()
        if user is None or not user.is_admin:
            return None
        try:
            matches = bool(user.verify_password(password))
        except Exception:
            return None
        if not matches or user.id is None:
            return None
        return int(user.id)
    finally:
        db.close()


def _ip_allowed(ip: str) -> bool:
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return False
    for item in ADMIN_ALLOWED_IPS:
        try:
            network = ipaddress.ip_network(item, strict=False)
        except ValueError:
            continue
        if address in network:
            return True
    return False
