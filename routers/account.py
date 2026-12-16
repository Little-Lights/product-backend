"""Your data and your account (item 15).

GET    /api/account/export          the family's data as a JSON file (owner or parent only)
GET    /api/account/deletion        is a deletion waiting, and what it would remove
POST   /api/account/deletion        ask to delete the account; it happens after 30 days
DELETE /api/account/deletion        change your mind (any time in those 30 days)
POST   /api/account/deletion/run    for the scheduler: delete accounts whose 30 days are over

Child mode can't reach any of these (utils/child_mode_guard.py refuses them, and each route checks too).
Until the 30 days are over nothing is removed and the person can sign in as normal.
"""
import hmac
import os
from datetime import date
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Header, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from db.models import Profile, User, get_db
from routers.child import require_verified
from routers.coins import child_mode_of
from schemas.account import DeletionRequest
from utils.account_data import (
    GRACE_DAYS,
    GRACE_PERIOD,
    days_left,
    export_family,
    family_impact,
    now,
    purge_due,
)
from utils.auth import get_current_user
from utils.email_sender import send_account_deletion_email
from utils.errors import error_response, rate_limited_response
from utils.invites import family_role
from utils.rate_limit import hit

router = APIRouter(prefix="/api/account")


def _child_mode() -> JSONResponse:
    return error_response(status.HTTP_403_FORBIDDEN, "A grown-up needs to do that outside child mode.", "child_mode")


def deletion_status(db: Session, user: Any) -> Dict[str, Any]:
    pending = user.delete_after is not None
    body: Dict[str, Any] = {
        "pending": pending,
        "grace_days": GRACE_DAYS,
        "requested_at": user.delete_requested_at.isoformat() if user.delete_requested_at else None,
        "delete_after": user.delete_after.isoformat() if user.delete_after else None,
        "days_left": days_left(user.delete_after) if pending else None,
        "will_remove": family_impact(db, user),
    }
    return body


@router.get("/export", response_model=None)
async def export_data(
    request: Request,
    profile_id: Optional[int] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Download everything about your family as JSON. profile_id is the family (default: your own)."""
    require_verified(current_user)
    if child_mode_of(request) is not None:
        return _child_mode()
    user: Any = current_user
    target = profile_id if profile_id is not None else (user.profile.id if user.profile else None)
    if target is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Family not found", "family_not_found")
    profile: Any = db.query(Profile).filter(Profile.id == target).first()
    role = family_role(db, user, target) if profile is not None else None
    if profile is None or role is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Family not found", "family_not_found")
    if role not in ("owner", "PARENT"):
        return error_response(status.HTTP_403_FORBIDDEN, "Only a parent can download the family's data.", "not_allowed")
    limit = hit(db, f"export:user:{user.id}", 5, 3600)
    if not limit.allowed:
        return rate_limited_response(limit.retry_after)
    body = export_family(db, user, profile)
    name = f"little-lights-export-{date.today().isoformat()}.json"
    return JSONResponse(body, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/deletion", response_model=None)
async def get_deletion(request: Request, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_verified(current_user)
    if child_mode_of(request) is not None:
        return _child_mode()
    return deletion_status(db, current_user)


@router.post("/deletion", response_model=None)
async def request_deletion(
    data: DeletionRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Ask to delete the account. Nothing goes for 30 days. Asking again keeps the first date."""
    require_verified(current_user)
    if child_mode_of(request) is not None:
        return _child_mode()
    user: Any = current_user
    if data.confirm_email.strip().lower() != (user.email or "").lower():
        return error_response(status.HTTP_400_BAD_REQUEST, "Type your account's email to confirm.", "email_mismatch")
    if user.delete_after is not None:
        return deletion_status(db, user)
    impact = family_impact(db, user)
    if impact["other_members"] and not data.acknowledge_family_removal:
        return JSONResponse(
            {
                "detail": "Other people use this family. Deleting your account removes it for them too.",
                "code": "family_has_members",
                "children": impact["children"],
                "other_members": impact["other_members"],
            },
            status_code=status.HTTP_409_CONFLICT,
        )
    limit = hit(db, f"delete-account:user:{user.id}", 5, 3600)
    if not limit.allowed:
        return rate_limited_response(limit.retry_after)
    moment = now()
    user.delete_requested_at = moment
    user.delete_after = moment + GRACE_PERIOD
    db.commit()
    db.refresh(user)
    send_account_deletion_email(user.email, user.delete_after.date().isoformat(), GRACE_DAYS)
    return JSONResponse(deletion_status(db, user), status_code=status.HTTP_201_CREATED)


@router.delete("/deletion", response_model=None)
async def cancel_deletion(request: Request, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Keep the account. Works until the 30 days are over."""
    require_verified(current_user)
    if child_mode_of(request) is not None:
        return _child_mode()
    user: Any = current_user
    if user.delete_after is None:
        return error_response(status.HTTP_404_NOT_FOUND, "No deletion is waiting.", "no_deletion_pending")
    if user.delete_after <= now():
        return error_response(status.HTTP_410_GONE, "The 30 days are over, so this can't be undone.", "grace_over")
    user.delete_requested_at = None
    user.delete_after = None
    db.commit()
    db.refresh(user)
    return deletion_status(db, user)


@router.post("/deletion/run", response_model=None)
async def run_deletion_job(x_job_token: Optional[str] = Header(None), db: Session = Depends(get_db)):
    """For a scheduler only. Needs header X-Job-Token equal to ACCOUNT_JOB_TOKEN from .env (32+ characters)."""
    expected = os.getenv("ACCOUNT_JOB_TOKEN") or ""
    if len(expected) < 32:
        return error_response(status.HTTP_503_SERVICE_UNAVAILABLE, "The deletion job is switched off.", "job_disabled")
    if not x_job_token or not hmac.compare_digest(x_job_token, expected):
        return error_response(status.HTTP_403_FORBIDDEN, "Wrong job token.", "bad_job_token")
    return purge_due(db)
