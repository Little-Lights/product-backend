"""Fixed-window rate limits stored in the rate_limits table.

Ported from full-code's utils/rate_limit.py, simplified so it runs on any
database through the request's own session (Postgres row lock, SQLite in tests).
"""
import hashlib
import ipaddress
from datetime import datetime, timedelta
from typing import Any, NamedTuple

from fastapi import Request
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from db.models import RateLimit
from utils.settings import CLIENT_IP_HEADER, ENV, otp_pepper


class LimitResult(NamedTuple):
    allowed: bool
    retry_after: int


def email_key(action: str, email: str) -> str:
    digest = hashlib.sha256((otp_pepper() + email.strip().lower()).encode("utf-8")).hexdigest()
    return f"{action}:email:{digest}"


def ip_key(action: str, ip: str) -> str:
    digest = hashlib.sha256((otp_pepper() + ip.strip().lower()).encode("utf-8")).hexdigest()
    return f"{action}:ip:{digest}"


def client_ip(request: Request) -> str:
    name = CLIENT_IP_HEADER
    if ENV != "dev" and name:
        value = (request.headers.get(name) or "").strip()
        if _one_ip(value):
            return value
    client = request.client
    if client is None or not client.host:
        return ""
    return client.host


def hit(db: Session, key: str, limit: int, window_seconds: int, _retry: bool = True) -> LimitResult:
    """Count one try for key. Not allowed once more than limit tries fall in the window."""
    if limit < 1 or window_seconds < 1 or not 1 <= len(key) <= 200:
        raise ValueError("bad rate limit arguments")
    now = datetime.now()
    window = timedelta(seconds=window_seconds)
    row: Any = db.query(RateLimit).filter(RateLimit.key == key).with_for_update().first()
    if row is None:
        row = RateLimit(key=key, window_start=now, count=0)
        db.add(row)
    if row.locked_until is not None and row.locked_until > now:
        wait = _wait(row.locked_until - now)
        db.commit()
        return LimitResult(False, wait)
    if row.window_start + window <= now:
        row.window_start = now
        row.count = 0
    row.count = (row.count or 0) + 1
    count = row.count
    window_end = row.window_start + window
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        if _retry:
            return hit(db, key, limit, window_seconds, _retry=False)
        raise
    if count > limit:
        return LimitResult(False, _wait(window_end - now))
    return LimitResult(True, 0)


def _wait(delta: timedelta) -> int:
    seconds = int(delta.total_seconds())
    if delta.total_seconds() > seconds:
        seconds += 1
    return max(seconds, 1)


def _one_ip(value: str) -> bool:
    if not value or "," in value or any(ch.isspace() for ch in value):
        return False
    try:
        ipaddress.ip_address(value)
    except ValueError:
        return False
    return True
