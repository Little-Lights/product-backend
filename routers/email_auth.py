"""Passwordless sign-in with a 6-digit email code.

Added beside the password routes in routers/users.py, which are unchanged.
Codes live in verification_otps with purpose "sign_in", stored as a hash.
Those rows are saved with is_used=True so the older password routes
(verify-email, reset-password), which only read unused rows, never see them.
Signing in uses create_session, exactly like POST /api/auth/login, so
get_current_user works the same for both.
"""
import hashlib
import hmac
import secrets
from datetime import datetime
from typing import Any, Union

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy import desc, func
from sqlalchemy.orm import Session

from db.models import Profile, RoleType, User, VerificationOTP, get_db
from utils.invites import find_invitation_by_code, invitation_problem
from utils.notify import notify_user, owner_user, safe_notify
from schemas.email_auth import (
    EmailAuthError,
    EmailStartRequest,
    EmailStartResult,
    EmailVerifyRequest,
    EmailVerifyResult,
)
from utils.auth import create_session
from utils.email_sender import send_sign_in_code_email
from utils.expiry import CODE_TTL
from utils.errors import (
    ACCOUNT_DISABLED,
    ACCOUNT_DISABLED_DETAIL,
    CODE_EXPIRED,
    CODE_EXPIRED_DETAIL,
    EMAIL_FAILED,
    EMAIL_FAILED_DETAIL,
    INVITATION_EMAIL_MISMATCH,
    INVITATION_NOT_FOUND,
    NO_CODE,
    NO_CODE_DETAIL,
    NOT_CONFIGURED,
    NOT_CONFIGURED_DETAIL,
    RESEND_TOO_SOON,
    RESEND_TOO_SOON_DETAIL,
    SAVE_FAILED,
    SAVE_FAILED_DETAIL,
    TOO_MANY_ATTEMPTS,
    TOO_MANY_ATTEMPTS_DETAIL,
    WRONG_CODE,
    WRONG_CODE_DETAIL,
    error_response,
    rate_limited_response,
)
from utils.rate_limit import client_ip, email_key, hit, ip_key
from utils.settings import NotConfiguredError, otp_pepper

router = APIRouter(prefix="/api/auth")

SIGN_IN = "sign_in"
RESEND_AFTER_SECONDS = 60
MAX_CODE_ATTEMPTS = 5
# (tries, window in seconds)
START_EMAIL_LIMIT = (5, 3600)
START_IP_LIMIT = (20, 3600)
VERIFY_EMAIL_LIMIT = (10, 900)
VERIFY_IP_LIMIT = (50, 900)


def _normalize(email: str) -> str:
    return email.strip().lower()


def _hash_code(email: str, code: str) -> str:
    message = f"{email}:{code}".encode("utf-8")
    return hmac.new(otp_pepper().encode("utf-8"), message, hashlib.sha256).hexdigest()


def _new_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def _active_codes(db: Session, email: str) -> Any:
    return db.query(VerificationOTP).filter(
        VerificationOTP.email == email,
        VerificationOTP.purpose == SIGN_IN,
        VerificationOTP.consumed_at.is_(None),
    )


def _not_configured() -> JSONResponse:
    return error_response(status.HTTP_503_SERVICE_UNAVAILABLE, NOT_CONFIGURED_DETAIL, NOT_CONFIGURED)


@router.post(
    "/email/start",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=None,
    responses={
        202: {"model": EmailStartResult},
        429: {"model": EmailAuthError, "description": "resend_too_soon or rate_limited"},
        503: {"model": EmailAuthError, "description": "email_failed or not_configured"},
    },
)
def email_start(
    request: Request, data: EmailStartRequest, db: Session = Depends(get_db)
) -> Union[dict, JSONResponse]:
    """Email a 6-digit sign-in code. Same answer whether or not the email has an account."""
    email = _normalize(data.email)
    try:
        otp_pepper()
    except NotConfiguredError:
        return _not_configured()

    now = datetime.now()
    latest: Any = _active_codes(db, email).order_by(
        desc(VerificationOTP.created_at), desc(VerificationOTP.id)
    ).first()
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
        hit(db, email_key("email_start", email), *START_EMAIL_LIMIT),
        hit(db, ip_key("email_start", client_ip(request)), *START_IP_LIMIT),
    ):
        if not result.allowed:
            return rate_limited_response(result.retry_after)

    code = _new_code()
    if not send_sign_in_code_email(email, code):
        return error_response(status.HTTP_503_SERVICE_UNAVAILABLE, EMAIL_FAILED_DETAIL, EMAIL_FAILED)

    # A new code replaces any older one that wasn't used.
    _active_codes(db, email).update({"consumed_at": now}, synchronize_session=False)
    db.add(
        VerificationOTP(
            email=email,
            # The password routes compare this column; keep it unguessable.
            otp=secrets.token_urlsafe(8)[:10],
            is_used=True,
            purpose=SIGN_IN,
            code_hash=_hash_code(email, code),
            attempts=0,
            created_at=now,
            expires_at=now + CODE_TTL,
        )
    )
    try:
        db.commit()
    except Exception:
        db.rollback()
        return error_response(status.HTTP_400_BAD_REQUEST, SAVE_FAILED_DETAIL, SAVE_FAILED)

    return {
        "message": "We sent a 6-digit code to that email.",
        "resend_after_seconds": RESEND_AFTER_SECONDS,
        "expires_in_seconds": int(CODE_TTL.total_seconds()),
    }


@router.post(
    "/email/verify",
    response_model=None,
    responses={
        200: {"model": EmailVerifyResult},
        400: {"model": EmailAuthError, "description": "wrong_code, code_expired, no_code, invitation_email_mismatch"},
        403: {"model": EmailAuthError, "description": "account_disabled"},
        404: {"model": EmailAuthError, "description": "invitation_not_found"},
        409: {"model": EmailAuthError, "description": "invite_used"},
        410: {"model": EmailAuthError, "description": "invite_expired, invite_cancelled"},
        429: {"model": EmailAuthError, "description": "too_many_attempts or rate_limited"},
    },
)
def email_verify(
    request: Request, data: EmailVerifyRequest, db: Session = Depends(get_db)
) -> Union[dict, JSONResponse]:
    """Check the code, then sign in, or create the account if the email is new."""
    email = _normalize(data.email)
    try:
        otp_pepper()
    except NotConfiguredError:
        return _not_configured()

    for result in (
        hit(db, email_key("email_verify", email), *VERIFY_EMAIL_LIMIT),
        hit(db, ip_key("email_verify", client_ip(request)), *VERIFY_IP_LIMIT),
    ):
        if not result.allowed:
            return rate_limited_response(result.retry_after)

    row: Any = _active_codes(db, email).order_by(
        desc(VerificationOTP.created_at), desc(VerificationOTP.id)
    ).first()
    if row is None:
        return error_response(status.HTTP_400_BAD_REQUEST, NO_CODE_DETAIL, NO_CODE)

    now = datetime.now()
    if row.expires_at <= now:
        return error_response(status.HTTP_400_BAD_REQUEST, CODE_EXPIRED_DETAIL, CODE_EXPIRED)
    if (row.attempts or 0) >= MAX_CODE_ATTEMPTS:
        return error_response(status.HTTP_429_TOO_MANY_REQUESTS, TOO_MANY_ATTEMPTS_DETAIL, TOO_MANY_ATTEMPTS)
    if not hmac.compare_digest(row.code_hash or "", _hash_code(email, data.code)):
        row.attempts = (row.attempts or 0) + 1
        attempts_left = MAX_CODE_ATTEMPTS - row.attempts
        db.commit()
        if attempts_left <= 0:
            return error_response(
                status.HTTP_429_TOO_MANY_REQUESTS, TOO_MANY_ATTEMPTS_DETAIL, TOO_MANY_ATTEMPTS
            )
        return error_response(
            status.HTTP_400_BAD_REQUEST, WRONG_CODE_DETAIL, WRONG_CODE, attempts_left=attempts_left
        )

    # The code is right. Only now do we look at the account.
    user: Any = db.query(User).filter(func.lower(User.email) == email).order_by(User.id).first()
    is_new_user = user is None
    if user is not None and not user.is_active:
        return error_response(status.HTTP_403_FORBIDDEN, ACCOUNT_DISABLED_DETAIL, ACCOUNT_DISABLED)

    role = RoleType.PARENT
    invitation: Any = None
    if data.invitation_code:
        # New and existing accounts can both join a family with an invite code.
        invitation = find_invitation_by_code(db, data.invitation_code)
        if invitation is None:
            return error_response(status.HTTP_404_NOT_FOUND, "Invitation not found", INVITATION_NOT_FOUND)
        if (invitation.email or "").strip().lower() != email:
            return error_response(
                status.HTTP_400_BAD_REQUEST,
                "This invitation was sent to a different email",
                INVITATION_EMAIL_MISMATCH,
            )
        problem = invitation_problem(invitation)
        if problem is not None:
            return error_response(problem.status_code, problem.detail, problem.code)
        if is_new_user:
            role = invitation.role

    row.consumed_at = now
    if is_new_user:
        user = User(email=email, is_verified=True)
        # No password yet. A random one keeps POST /login safe; the person can
        # set a real one later with request-password-reset.
        user.set_password(secrets.token_urlsafe(32))
        db.add(user)
        db.flush()
    else:
        user.is_verified = True

    profile: Any = db.query(Profile).filter(Profile.user_id == user.id).first()
    if profile is None:
        profile = Profile(user_id=user.id, name=data.name, role=role)
        db.add(profile)
    if invitation is not None:
        invitation.is_accepted = True
        invitation.accepted_at = now

    try:
        db.commit()
        db.refresh(user)
        db.refresh(profile)
    except Exception:
        db.rollback()
        return error_response(status.HTTP_400_BAD_REQUEST, SAVE_FAILED_DETAIL, SAVE_FAILED)

    create_session(request, user)
    body = {
        "user": {
            "id": user.id,
            "email": user.email,
            "is_verified": user.is_verified,
        },
        "profile": {
            "id": profile.id,
            "name": profile.name,
            "role": profile.role.name if profile.role else None,
        },
        "is_new_user": is_new_user,
        "message": "Signed in",
    }
    if invitation is not None:
        owner = owner_user(db, invitation.profile_id)
        if owner is not None:
            who = profile.name or user.email
            safe_notify(
                notify_user,
                db,
                owner.id,
                category="guardian",
                kind="invite_accepted",
                title="Invite accepted",
                body=f"{who} joined your family.",
                href="/(tabs)/family",
                child_id=invitation.child_id,
                actor_id=user.id,
                data={"invitation_id": invitation.id},
            )
        body["joined"] = {
            "child_id": invitation.child_id,
            "profile_id": invitation.profile_id,
            "role": invitation.role.name if invitation.role else None,
        }
    return body
