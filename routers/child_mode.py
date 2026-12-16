"""Child mode and the grown-up PIN that ends it.

Entering child mode is one tap with no PIN. Only leaving needs the PIN.
The PIN is per family (see utils/child_pin.py). Forgot-PIN codes reuse the
email sign-in code machinery with their own purpose, "child_pin_reset", so a
sign-in code can never reset a PIN and a PIN code can never sign anyone in.
"""
import hmac
import secrets
from datetime import datetime
from typing import Any, Optional, Union

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy import desc
from sqlalchemy.orm import Session

from db.models import User, VerificationOTP, get_db
from routers.child import access_level, child_dict, require_verified
from routers.email_auth import CODE_TTL, MAX_CODE_ATTEMPTS, RESEND_AFTER_SECONDS, _hash_code, _new_code
from schemas.child_mode import (
    ChildModeExit,
    ChildModeStart,
    PinChange,
    PinForgotReset,
    PinForgotStart,
    PinForgotVerify,
    PinSet,
    PinVerify,
)
from utils.auth import get_current_user
from utils.child_pin import (
    PIN_TRIES,
    active_child_mode,
    child_of,
    clear_wrong,
    end_child_mode,
    family_pin,
    locked_for,
    pin_matches,
    record_wrong,
    save_pin,
    start_child_mode,
    valid_pin,
)
from utils.email_sender import send_pin_reset_code_email
from utils.errors import (
    CODE_EXPIRED,
    CODE_EXPIRED_DETAIL,
    EMAIL_FAILED,
    EMAIL_FAILED_DETAIL,
    NO_CODE,
    NO_CODE_DETAIL,
    RESEND_TOO_SOON,
    RESEND_TOO_SOON_DETAIL,
    TOO_MANY_ATTEMPTS,
    TOO_MANY_ATTEMPTS_DETAIL,
    WRONG_CODE,
    WRONG_CODE_DETAIL,
    error_response,
    rate_limited_response,
)
from utils.rate_limit import email_key, hit

router = APIRouter(prefix="/api/auth")

PIN_RESET = "child_pin_reset"
FORGOT_START_LIMIT = (5, 3600)

PIN_FORMAT = "pin_format"
PIN_NOT_SET = "pin_not_set"
PIN_ALREADY_SET = "pin_already_set"
WRONG_PIN = "wrong_pin"
PIN_LOCKED = "pin_locked"
SAME_PIN = "same_pin"


def _pin_format() -> JSONResponse:
    return error_response(status.HTTP_400_BAD_REQUEST, "The PIN must be 4 numbers.", PIN_FORMAT)


def _family(db: Session, request: Request, user: Any, child_id: Optional[int]) -> Union[int, JSONResponse]:
    """The family whose PIN applies: child mode's family, the given child's family, or your own."""
    mode = active_child_mode(request)
    if mode is not None:
        return int(mode["profile_id"])
    if child_id is not None:
        child = child_of(db, child_id)
        if child is None or access_level(db, user, child) is None:
            return error_response(status.HTTP_404_NOT_FOUND, "Child not found", "child_not_found")
        return int(child.profile_id)
    return int(user.profile.id)


def _locked(wait: int, until: Optional[datetime]) -> JSONResponse:
    return error_response(
        status.HTTP_429_TOO_MANY_REQUESTS,
        f"{PIN_TRIES} wrong tries. You can try again in {wait} seconds.",
        PIN_LOCKED,
        headers={"Retry-After": str(wait)},
        retry_after_seconds=wait,
        locked_until=until.isoformat(timespec="seconds") if until else None,
    )


def _check_pin(db: Session, profile_id: int, pin: str) -> Optional[JSONResponse]:
    """None when the PIN is right. Otherwise the error to send back."""
    if not valid_pin(pin):
        return _pin_format()
    wait, until = locked_for(db, profile_id)
    if wait:
        return _locked(wait, until)
    row = family_pin(db, profile_id)
    if row is None:
        return error_response(status.HTTP_409_CONFLICT, "No PIN has been set yet.", PIN_NOT_SET)
    if pin_matches(row, pin):
        clear_wrong(db, profile_id)
        db.commit()
        return None
    tries_left, wait, until = record_wrong(db, profile_id)
    if wait:
        return _locked(wait, until)
    return error_response(
        status.HTTP_400_BAD_REQUEST, "That's not it. Try again.", WRONG_PIN, tries_left=tries_left
    )


def _status_body(db: Session, profile_id: int) -> dict:
    row: Any = family_pin(db, profile_id)
    wait, until = locked_for(db, profile_id)
    return {
        "profile_id": profile_id,
        "pin_set": row is not None,
        "updated_at": row.updated_at.isoformat(timespec="seconds") if row is not None else None,
        "locked": bool(wait),
        "retry_after_seconds": wait,
        "locked_until": until.isoformat(timespec="seconds") if until else None,
    }


# ---------- PIN ----------

@router.get("/child-pin", response_model=None)
async def child_pin_status(
    request: Request,
    child_id: Optional[int] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Is a PIN set for this family, and is it in a wait after wrong tries?"""
    family = _family(db, request, current_user, child_id)
    if isinstance(family, JSONResponse):
        return family
    return _status_body(db, family)


@router.post("/child-pin", status_code=status.HTTP_201_CREATED, response_model=None)
async def set_child_pin(
    data: PinSet,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Set the family PIN, once, on the first handover. Use change or forgot after that."""
    require_verified(current_user)
    user: Any = current_user
    if not valid_pin(data.pin):
        return _pin_format()
    family = _family(db, request, user, data.child_id)
    if isinstance(family, JSONResponse):
        return family
    if family_pin(db, family) is not None:
        return error_response(
            status.HTTP_409_CONFLICT, "This family already has a PIN. Change it in Profile.", PIN_ALREADY_SET
        )
    save_pin(db, family, data.pin, user.id)
    db.commit()
    return JSONResponse(_status_body(db, family), status_code=status.HTTP_201_CREATED)


@router.post("/child-pin/verify", response_model=None)
async def verify_child_pin(
    data: PinVerify,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Check the PIN. In child mode a right PIN also ends child mode."""
    family = _family(db, request, current_user, data.child_id)
    if isinstance(family, JSONResponse):
        return family
    problem = _check_pin(db, family, data.pin)
    if problem is not None:
        return problem
    return {"detail": "PIN is right", "child_mode_ended": end_child_mode(request)}


@router.post("/child-pin/change", response_model=None)
async def change_child_pin(
    data: PinChange,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Change the PIN with the current one. Wrong current PINs count towards the wait."""
    require_verified(current_user)
    user: Any = current_user
    if not valid_pin(data.new_pin):
        return _pin_format()
    family = _family(db, request, user, data.child_id)
    if isinstance(family, JSONResponse):
        return family
    problem = _check_pin(db, family, data.current_pin)
    if problem is not None:
        return problem
    if data.new_pin == data.current_pin:
        return error_response(status.HTTP_400_BAD_REQUEST, "Pick a PIN that's different from the old one.", SAME_PIN)
    save_pin(db, family, data.new_pin, user.id)
    db.commit()
    return _status_body(db, family)


# ---------- forgot PIN (email code) ----------

def _active_codes(db: Session, email: str) -> Any:
    return db.query(VerificationOTP).filter(
        VerificationOTP.email == email,
        VerificationOTP.purpose == PIN_RESET,
        VerificationOTP.consumed_at.is_(None),
    )


def _check_code(db: Session, email: str, code: str) -> Union[Any, JSONResponse]:
    """The matching code row, or the error. Wrong codes count; five end the code."""
    row: Any = _active_codes(db, email).order_by(
        desc(VerificationOTP.created_at), desc(VerificationOTP.id)
    ).first()
    if row is None:
        return error_response(status.HTTP_400_BAD_REQUEST, NO_CODE_DETAIL, NO_CODE)
    if row.expires_at <= datetime.now():
        return error_response(status.HTTP_400_BAD_REQUEST, CODE_EXPIRED_DETAIL, CODE_EXPIRED)
    if (row.attempts or 0) >= MAX_CODE_ATTEMPTS:
        return error_response(status.HTTP_429_TOO_MANY_REQUESTS, TOO_MANY_ATTEMPTS_DETAIL, TOO_MANY_ATTEMPTS)
    if not hmac.compare_digest(row.code_hash or "", _hash_code(email, (code or "").strip())):
        row.attempts = (row.attempts or 0) + 1
        left = MAX_CODE_ATTEMPTS - row.attempts
        db.commit()
        if left <= 0:
            return error_response(status.HTTP_429_TOO_MANY_REQUESTS, TOO_MANY_ATTEMPTS_DETAIL, TOO_MANY_ATTEMPTS)
        return error_response(status.HTTP_400_BAD_REQUEST, WRONG_CODE_DETAIL, WRONG_CODE, attempts_left=left)
    return row


@router.post("/child-pin/forgot/start", status_code=status.HTTP_202_ACCEPTED, response_model=None)
async def forgot_pin_start(
    data: PinForgotStart,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Email a 6-digit code to the signed-in grown-up so they can set a new PIN."""
    user: Any = current_user
    family = _family(db, request, user, data.child_id)
    if isinstance(family, JSONResponse):
        return family
    email = user.email.strip().lower()
    now = datetime.now()
    latest: Any = _active_codes(db, email).order_by(desc(VerificationOTP.created_at)).first()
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
    result = hit(db, email_key("child_pin_reset_start", email), *FORGOT_START_LIMIT)
    if not result.allowed:
        return rate_limited_response(result.retry_after)
    code = _new_code()
    if not send_pin_reset_code_email(email, code):
        return error_response(status.HTTP_503_SERVICE_UNAVAILABLE, EMAIL_FAILED_DETAIL, EMAIL_FAILED)
    _active_codes(db, email).update({"consumed_at": now}, synchronize_session=False)
    db.add(VerificationOTP(
        email=email,
        # The password routes compare this column; keep it unguessable, as in email sign-in.
        otp=secrets.token_urlsafe(8)[:10],
        is_used=True,
        purpose=PIN_RESET,
        code_hash=_hash_code(email, code),
        attempts=0,
        created_at=now,
        expires_at=now + CODE_TTL,
    ))
    db.commit()
    return JSONResponse(
        {
            "message": "We sent a 6-digit code to your email.",
            "email": email,
            "resend_after_seconds": RESEND_AFTER_SECONDS,
            "expires_in_seconds": int(CODE_TTL.total_seconds()),
        },
        status_code=status.HTTP_202_ACCEPTED,
    )


@router.post("/child-pin/forgot/verify", response_model=None)
async def forgot_pin_verify(
    data: PinForgotVerify,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Check the email code before showing the new-PIN screen. Does not use it up."""
    user: Any = current_user
    row = _check_code(db, user.email.strip().lower(), data.code)
    if isinstance(row, JSONResponse):
        return row
    return {"detail": "Code is right"}


@router.post("/child-pin/forgot/reset", response_model=None)
async def forgot_pin_reset(
    data: PinForgotReset,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Set a new PIN with the email code. Clears the wait and ends child mode."""
    user: Any = current_user
    if not valid_pin(data.new_pin):
        return _pin_format()
    family = _family(db, request, user, data.child_id)
    if isinstance(family, JSONResponse):
        return family
    row = _check_code(db, user.email.strip().lower(), data.code)
    if isinstance(row, JSONResponse):
        return row
    row.consumed_at = datetime.now()
    save_pin(db, family, data.new_pin, user.id)
    clear_wrong(db, family)
    db.commit()
    body = _status_body(db, family)
    body["child_mode_ended"] = end_child_mode(request)
    return body


# ---------- child mode ----------

@router.post("/child-mode", response_model=None)
async def enter_child_mode(
    data: ChildModeStart,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """One tap, no PIN. Needs a family PIN to exist, so leaving is always protected."""
    require_verified(current_user)
    child = child_of(db, data.child_id)
    access = access_level(db, current_user, child) if child is not None else None
    if child is None or access is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Child not found", "child_not_found")
    if family_pin(db, child.profile_id) is None:
        return error_response(
            status.HTTP_409_CONFLICT, "Set a grown-up PIN first.", PIN_NOT_SET, profile_id=child.profile_id
        )
    mode = start_child_mode(request, child)
    return {"active": True, "started_at": mode["started_at"], "child": child_dict(child, access)}


@router.get("/child-mode", response_model=None)
async def child_mode_status(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    mode = active_child_mode(request)
    if mode is None:
        return {"active": False, "started_at": None, "child": None}
    child = child_of(db, int(mode["child_id"]))
    access = access_level(db, current_user, child) if child is not None else None
    return {
        "active": True,
        "started_at": mode.get("started_at"),
        "child": child_dict(child, access) if child is not None and access is not None else None,
    }


@router.post("/child-mode/exit", response_model=None)
async def exit_child_mode(
    data: ChildModeExit,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Back to the parent app. Needs the family PIN."""
    mode = active_child_mode(request)
    if mode is None:
        return error_response(status.HTTP_409_CONFLICT, "Child mode is not on.", "not_in_child_mode")
    problem = _check_pin(db, int(mode["profile_id"]), data.pin)
    if problem is not None:
        return problem
    end_child_mode(request)
    return {"active": False, "detail": "Welcome back"}
