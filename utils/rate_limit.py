import hashlib
import ipaddress
import secrets
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Generator, NamedTuple

from fastapi import Request
from fastapi.responses import JSONResponse
from sqlalchemy import and_, case
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session
from sqlalchemy.sql import literal_column

from db.models import RateLimit, SessionLocal
from utils.errors import RATE_LIMITED, RATE_LIMITED_DETAIL
from utils.settings import CLIENT_IP_HEADER, ENV, OTP_PEPPER


class LimitResult(NamedTuple):
    allowed: bool
    retry_after: int


class RateLimitedError(Exception):
    def __init__(self, retry_after: int) -> None:
        self.retry_after = retry_after


@contextmanager
def _own_session() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def email_key(action: str, email: str) -> str:
    digest = hashlib.sha256((OTP_PEPPER + email.strip().lower()).encode("utf-8")).hexdigest()
    return f"{action}:email:{digest}"


def ip_key(action: str, ip: str) -> str:
    digest = hashlib.sha256((OTP_PEPPER + ip.strip().lower()).encode("utf-8")).hexdigest()
    return f"{action}:ip:{digest}"


def client_ip(request: Request) -> str:
    if ENV == "dev":
        return _peer_ip(request)
    name = CLIENT_IP_HEADER.strip()
    if not name:
        return _peer_ip(request)
    raw = request.headers.get(name)
    if raw is None:
        return _peer_ip(request)
    value = raw.strip()
    if not _one_ip(value):
        return _peer_ip(request)
    return value


def hit(key: str, limit: int, window_seconds: int) -> LimitResult:
    _check_call(key, limit, window_seconds)
    now = datetime.now(timezone.utc)
    one_second: Any = literal_column("INTERVAL '1 second'")
    lock_col = RateLimit.__table__.c.locked_until
    start_col = RateLimit.__table__.c.window_start
    count_col = RateLimit.__table__.c.count
    is_locked = and_(lock_col.is_not(None), lock_col > now)
    is_expired = (start_col + (one_second * window_seconds)) <= now
    stmt: Any = insert(RateLimit).values(
        key=key,
        window_start=now,
        count=1,
        locked_until=None,
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=["key"],
        set_={
            "window_start": case(
                (is_locked, start_col),
                (is_expired, now),
                else_=start_col,
            ),
            "count": case(
                (is_locked, count_col),
                (is_expired, 1),
                else_=count_col + 1,
            ),
        },
    ).returning(start_col, count_col, lock_col)
    with _own_session() as db:
        _maybe_purge(db, now)
        row = db.execute(stmt).one()
    window_start, count, locked_until = row
    if locked_until is not None and locked_until > now:
        return LimitResult(False, _wait(locked_until - now))
    if count > limit:
        end = window_start + timedelta(seconds=window_seconds)
        return LimitResult(False, _wait(end - now))
    return LimitResult(True, 0)


def lock(key: str, seconds: int) -> None:
    if not isinstance(seconds, int) or isinstance(seconds, bool) or seconds < 1:
        raise ValueError("seconds must be an integer >= 1")
    if len(key) < 1 or len(key) > 200:
        raise ValueError("key length must be 1 to 200")
    now = datetime.now(timezone.utc)
    until = now + timedelta(seconds=seconds)
    stmt: Any = insert(RateLimit).values(
        key=key,
        window_start=now,
        count=0,
        locked_until=until,
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=["key"],
        set_={"locked_until": until},
    )
    with _own_session() as db:
        db.execute(stmt)


def raise_rate_limited(result: LimitResult) -> None:
    if result.allowed:
        return
    raise RateLimitedError(result.retry_after)


def rate_limited_response(retry_after: int) -> JSONResponse:
    return JSONResponse(
        status_code=429,
        content={"detail": RATE_LIMITED_DETAIL, "code": RATE_LIMITED},
        headers={"Retry-After": str(retry_after)},
    )


def rate_limited_handler(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, RateLimitedError):
        raise exc
    return rate_limited_response(exc.retry_after)


def _check_call(key: str, limit: int, window_seconds: int) -> None:
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        raise ValueError("limit must be an integer >= 1")
    if not isinstance(window_seconds, int) or isinstance(window_seconds, bool) or window_seconds < 1:
        raise ValueError("window_seconds must be an integer >= 1")
    if len(key) < 1 or len(key) > 200:
        raise ValueError("key length must be 1 to 200")


def _maybe_purge(db: Session, now: datetime) -> None:
    if secrets.randbelow(100) != 0:
        return
    cutoff = now - timedelta(days=1)
    start_col = RateLimit.__table__.c.window_start
    lock_col = RateLimit.__table__.c.locked_until
    db.query(RateLimit).filter(
        start_col < cutoff,
        (lock_col.is_(None)) | (lock_col < now),
    ).delete(synchronize_session=False)


def _wait(delta: timedelta) -> int:
    seconds = int(delta.total_seconds())
    if delta.total_seconds() > seconds:
        seconds += 1
    if seconds < 1:
        return 1
    return seconds


def _peer_ip(request: Request) -> str:
    client = request.client
    if client is None or not client.host:
        return ""
    return client.host


def _one_ip(value: str) -> bool:
    if not value or "," in value or any(ch.isspace() for ch in value):
        return False
    try:
        ipaddress.ip_address(value)
    except ValueError:
        return False
    return True
