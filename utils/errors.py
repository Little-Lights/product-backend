import logging
from typing import Dict

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

logger = logging.getLogger("littlelights")

SAVE_FAILED_DETAIL = "Could not save that. Please try again."
INVALID_INPUT_DETAIL = "That value is not valid."
INTERNAL_DETAIL = "Something went wrong. Please try again."
RATE_LIMITED_DETAIL = "Too many tries. Please wait a minute and try again."

BAD_REQUEST = "bad_request"
UNAUTHORIZED = "unauthorized"
FORBIDDEN = "forbidden"
NOT_FOUND = "not_found"
RATE_LIMITED = "rate_limited"
INTERNAL_ERROR = "internal_error"

STATUS_CODES: Dict[int, str] = {
    400: BAD_REQUEST,
    401: UNAUTHORIZED,
    403: FORBIDDEN,
    404: NOT_FOUND,
    429: RATE_LIMITED,
}


def code_for_status(status_code: int) -> str:
    return STATUS_CODES.get(status_code, "error")


def error_body(detail: str, code: str) -> Dict[str, str]:
    return {"detail": detail, "code": code}


def log_failure(exc: BaseException) -> None:
    logger.error("request failed", exc_info=exc)


def save_failed(exc: BaseException) -> HTTPException:
    log_failure(exc)
    return HTTPException(status_code=400, detail=SAVE_FAILED_DETAIL)


def invalid_input(exc: BaseException) -> HTTPException:
    log_failure(exc)
    return HTTPException(status_code=400, detail=INVALID_INPUT_DETAIL)


def http_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, HTTPException):
        raise exc
    if isinstance(exc.detail, str):
        detail = exc.detail
    else:
        detail = INTERNAL_DETAIL
    headers = exc.headers
    return JSONResponse(
        status_code=exc.status_code,
        content=error_body(detail, code_for_status(exc.status_code)),
        headers=headers,
    )


def unhandled_handler(request: Request, exc: Exception) -> JSONResponse:
    log_failure(exc)
    return JSONResponse(
        status_code=500,
        content=error_body(INTERNAL_DETAIL, INTERNAL_ERROR),
    )
