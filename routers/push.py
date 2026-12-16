"""Push tokens and the reminder job trigger.

POST/DELETE /api/push/tokens: the app registers or removes the Expo push token of
the device it runs on. One token belongs to one user; registering it again moves
it to whoever is signed in now.

POST /api/push/reminders/run: for a cron service. Needs header X-Job-Token equal
to REMINDER_JOB_TOKEN from .env. If that is unset (or shorter than 32 characters)
the endpoint is switched off and answers 503.
"""
import hmac
import os
from datetime import datetime
from typing import Any, Optional

from fastapi import APIRouter, Depends, Header, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from db.models import PushToken, User, get_db
from schemas.routine import PushTokenIn, PushTokenOut
from utils.auth import get_current_user
from utils.errors import error_response
from utils.push_notification import is_expo_token
from utils.reminders import run_reminders

router = APIRouter(prefix="/api/push")


def token_dict(token: Any) -> dict:
    return {
        "id": token.id,
        "token": token.token,
        "device_id": token.device_id,
        "platform": token.platform,
        "created_at": token.created_at.isoformat() if token.created_at else None,
        "last_seen_at": token.last_seen_at.isoformat() if token.last_seen_at else None,
    }


@router.post("/tokens", response_model=None)
async def register_token(
    data: PushTokenIn,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Save this device's Expo push token. Safe to call on every app start."""
    if not is_expo_token(data.token):
        return error_response(status.HTTP_400_BAD_REQUEST, "That is not an Expo push token.", "bad_push_token")
    user: Any = current_user
    token: Any = db.query(PushToken).filter(PushToken.token == data.token).first()
    created = token is None
    if created:
        token = PushToken(token=data.token)
        db.add(token)
    token.user_id = user.id
    token.device_id = data.device_id
    token.platform = data.platform
    token.last_seen_at = datetime.now()
    token.disabled_at = None
    if data.device_id:
        # A device has one live token: drop this user's older token for the same device.
        db.query(PushToken).filter(
            PushToken.user_id == user.id, PushToken.device_id == data.device_id, PushToken.token != data.token
        ).delete(synchronize_session=False)
    db.commit()
    db.refresh(token)
    return JSONResponse(token_dict(token), status_code=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


@router.delete("/tokens", response_model=None)
async def unregister_token(
    data: PushTokenOut,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Remove this device's token (call on sign out or when notifications are turned off)."""
    token: Any = db.query(PushToken).filter(PushToken.token == data.token, PushToken.user_id == current_user.id).first()
    if token is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Token not found", "push_token_not_found")
    db.delete(token)
    db.commit()
    return {"detail": "Token removed"}


@router.post("/reminders/run", response_model=None)
async def run_reminder_job(
    x_job_token: Optional[str] = Header(None),
    db: Session = Depends(get_db),
):
    """Send due reminders now. For a scheduler only."""
    expected = os.getenv("REMINDER_JOB_TOKEN") or ""
    if len(expected) < 32:
        return error_response(status.HTTP_503_SERVICE_UNAVAILABLE, "The reminder job is switched off.", "job_disabled")
    if not x_job_token or not hmac.compare_digest(x_job_token, expected):
        return error_response(status.HTTP_403_FORBIDDEN, "Wrong job token.", "bad_job_token")
    return run_reminders(db)
