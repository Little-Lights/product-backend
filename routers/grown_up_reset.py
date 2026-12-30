"""Forgotten grown-up code: email a 6-digit code. The 4-digit code stays on the phone."""
import hmac
import secrets
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy import desc
from sqlalchemy.orm import Session

from db.models import User, VerificationOTP, get_db
from routers.child import require_verified
from routers.email_auth import CODE_TTL, MAX_CODE_ATTEMPTS, RESEND_AFTER_SECONDS, _hash_code, _new_code
from schemas.games_catalog import GrownUpResetSend, GrownUpResetVerify
from utils.auth import get_current_user
from utils.email_sender import send_pin_reset_code_email
from utils.errors import (
    EMAIL_FAILED,
    EMAIL_FAILED_DETAIL,
    RESEND_TOO_SOON,
    RESEND_TOO_SOON_DETAIL,
    TOO_MANY_ATTEMPTS,
    TOO_MANY_ATTEMPTS_DETAIL,
    error_response,
    rate_limited_response,
)
from utils.rate_limit import client_ip, email_key, hit, ip_key

router = APIRouter(prefix="/api/auth")

PURPOSE = "grown_up_reset"
START_EMAIL_LIMIT = (5, 3600)
START_IP_LIMIT = (20, 3600)
VERIFY_EMAIL_LIMIT = (10, 900)
VERIFY_IP_LIMIT = (50, 900)


def _email_of(user: Any) -> str:
    return (user.email or "").strip().lower()


def _active_codes(db: Session, email: str) -> Any:
    return db.query(VerificationOTP).filter(
        VerificationOTP.email == email,
        VerificationOTP.purpose == PURPOSE,
        VerificationOTP.consumed_at.is_(None),
    )


def _lock_latest(db: Session, email: str) -> Any:
    query = _active_codes(db, email).order_by(desc(VerificationOTP.created_at), desc(VerificationOTP.id))
    bind = db.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        query = query.with_for_update()
    return query.first()


@router.post("/grown-up-reset/send", response_model=None)
def grown_up_reset_send(
    request: Request,
    data: GrownUpResetSend,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    _ = data
    email = _email_of(current_user)
    now = datetime.now()
    latest: Any = _active_codes(db, email).order_by(desc(VerificationOTP.created_at), desc(VerificationOTP.id)).first()
    if latest is not None and latest.created_at is not None:
        wait = RESEND_AFTER_SECONDS - int((now - latest.created_at).total_seconds())
        if wait > 0:
            return error_response(
                status.HTTP_429_TOO_MANY_REQUESTS,
                RESEND_TOO_SOON_DETAIL,
                RESEND_TOO_SOON,
                headers={"Retry-After": str(wait)},
                resend_after_seconds=wait,
            )
    for result in (
        hit(db, email_key("grown_up_reset_start", email), *START_EMAIL_LIMIT),
        hit(db, ip_key("grown_up_reset_start", client_ip(request)), *START_IP_LIMIT),
    ):
        if not result.allowed:
            return rate_limited_response(result.retry_after)
    code = _new_code()
    if not send_pin_reset_code_email(email, code):
        return error_response(status.HTTP_503_SERVICE_UNAVAILABLE, EMAIL_FAILED_DETAIL, EMAIL_FAILED)
    _active_codes(db, email).update({"consumed_at": now}, synchronize_session=False)
    db.add(VerificationOTP(
        email=email,
        otp=secrets.token_urlsafe(8)[:10],
        is_used=True,
        purpose=PURPOSE,
        code_hash=_hash_code(email, code),
        attempts=0,
        created_at=now,
        expires_at=now + CODE_TTL,
    ))
    db.commit()
    return {"sent": True}


@router.post("/grown-up-reset/verify", response_model=None)
def grown_up_reset_verify(
    request: Request,
    data: GrownUpResetVerify,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    email = _email_of(current_user)
    for result in (
        hit(db, email_key("grown_up_reset_verify", email), *VERIFY_EMAIL_LIMIT),
        hit(db, ip_key("grown_up_reset_verify", client_ip(request)), *VERIFY_IP_LIMIT),
    ):
        if not result.allowed:
            return rate_limited_response(result.retry_after)
    code = data.code if isinstance(data.code, str) else ""
    if len(code) != 6 or not code.isdigit():
        return {"ok": False}
    row = _lock_latest(db, email)
    if row is None:
        return {"ok": False}
    now = datetime.now()
    if row.expires_at <= now:
        return {"ok": False}
    if (row.attempts or 0) >= MAX_CODE_ATTEMPTS:
        row.consumed_at = now
        db.commit()
        return error_response(status.HTTP_429_TOO_MANY_REQUESTS, TOO_MANY_ATTEMPTS_DETAIL, TOO_MANY_ATTEMPTS)
    if not hmac.compare_digest(row.code_hash or "", _hash_code(email, code.strip())):
        row.attempts = (row.attempts or 0) + 1
        if row.attempts >= MAX_CODE_ATTEMPTS:
            row.consumed_at = now
            db.commit()
            return error_response(status.HTTP_429_TOO_MANY_REQUESTS, TOO_MANY_ATTEMPTS_DETAIL, TOO_MANY_ATTEMPTS)
        db.commit()
        return {"ok": False}
    row.consumed_at = now
    db.commit()
    return {"ok": True}
