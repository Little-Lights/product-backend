"""Error bodies for the email sign-in code routes.

Same shape as the rest of the API ({"detail": ...}) plus a stable "code" the
app can switch on.
"""
from typing import Any, Dict, Optional

from fastapi.responses import JSONResponse

RATE_LIMITED = "rate_limited"
RATE_LIMITED_DETAIL = "Too many tries. Please wait a minute and try again."

RESEND_TOO_SOON = "resend_too_soon"
RESEND_TOO_SOON_DETAIL = "A code was just sent. You can ask for a new one soon."

NO_CODE = "no_code"
NO_CODE_DETAIL = "There's no active code for this email. Ask for a new one."

WRONG_CODE = "wrong_code"
WRONG_CODE_DETAIL = "That code isn't right. Check the email and try again."

CODE_EXPIRED = "code_expired"
CODE_EXPIRED_DETAIL = "That code has expired. Ask for a new one."

TOO_MANY_ATTEMPTS = "too_many_attempts"
TOO_MANY_ATTEMPTS_DETAIL = "Too many wrong codes. Ask for a new one."

EMAIL_FAILED = "email_failed"
EMAIL_FAILED_DETAIL = "We couldn't send the code. Please try again."

NOT_CONFIGURED = "not_configured"
NOT_CONFIGURED_DETAIL = "Sign-in by code isn't set up on this server yet."

ACCOUNT_DISABLED = "account_disabled"
ACCOUNT_DISABLED_DETAIL = "This account is turned off."

INVITATION_NOT_FOUND = "invitation_not_found"
INVITATION_EMAIL_MISMATCH = "invitation_email_mismatch"

SAVE_FAILED = "save_failed"
SAVE_FAILED_DETAIL = "Could not save that. Please try again."


def error_response(
    status_code: int,
    detail: str,
    code: str,
    headers: Optional[Dict[str, str]] = None,
    **extra: Any,
) -> JSONResponse:
    body: Dict[str, Any] = {"detail": detail, "code": code}
    body.update(extra)
    return JSONResponse(status_code=status_code, content=body, headers=headers)


def rate_limited_response(retry_after: int) -> JSONResponse:
    return error_response(
        429,
        RATE_LIMITED_DETAIL,
        RATE_LIMITED,
        headers={"Retry-After": str(retry_after)},
        retry_after_seconds=retry_after,
    )
