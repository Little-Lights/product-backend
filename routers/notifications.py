"""In-app notification inbox and preference management."""
from datetime import datetime
from typing import Any, Optional

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from db.models import Notification, User, get_db
from schemas.notifications import NotificationPrefsUpdate
from utils.auth import get_current_user
from utils.errors import error_response
from utils.notify import PREF_FIELDS, notification_dict, prefs_dict, prefs_for

router = APIRouter(prefix="/api/notifications")


@router.get("", response_model=None)
def list_notifications(
    unread: bool = False,
    limit: int = Query(50, ge=1, le=100),
    before_id: Optional[int] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = db.query(Notification).filter(Notification.user_id == current_user.id)
    if unread:
        query = query.filter(Notification.read_at == None)  # noqa: E711
    if before_id:
        query = query.filter(Notification.id < before_id)
    rows: Any = query.order_by(Notification.id.desc()).limit(limit).all()
    unread_count = (
        db.query(Notification)
        .filter(Notification.user_id == current_user.id, Notification.read_at == None)  # noqa: E711
        .count()
    )
    return {"notifications": [notification_dict(row) for row in rows], "unread_count": unread_count}


@router.get("/unread-count", response_model=None)
def unread_count(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    count = (
        db.query(Notification)
        .filter(Notification.user_id == current_user.id, Notification.read_at == None)  # noqa: E711
        .count()
    )
    return {"unread_count": count}


@router.post("/read-all", response_model=None)
def read_all(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    now = datetime.now()
    db.query(Notification).filter(
        Notification.user_id == current_user.id, Notification.read_at == None  # noqa: E711
    ).update({"read_at": now}, synchronize_session=False)
    db.commit()
    return {"unread_count": 0}


@router.post("/{notification_id}/read", response_model=None)
def read_one(
    notification_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row: Any = (
        db.query(Notification)
        .filter(Notification.id == notification_id, Notification.user_id == current_user.id)
        .first()
    )
    if row is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Notification not found", "notification_not_found")
    if row.read_at is None:
        row.read_at = datetime.now()
        db.commit()
        db.refresh(row)
    return notification_dict(row)


@router.get("/prefs", response_model=None)
def get_prefs(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return prefs_dict(prefs_for(db, current_user.id))


@router.patch("/prefs", response_model=None)
def patch_prefs(
    data: NotificationPrefsUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = prefs_for(db, current_user.id)
    changes = data.model_dump(exclude_unset=True)
    if not changes:
        return prefs_dict(row)
    for field in PREF_FIELDS:
        if field in changes and changes[field] is not None:
            setattr(row, field, bool(changes[field]))
    row.updated_at = datetime.now()
    db.commit()
    db.refresh(row)
    return prefs_dict(row)
