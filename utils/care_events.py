"""Write Care access-history rows. A failure here must never undo the original save."""
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy.orm import Session

from db.models import CareAccessEvent, User


def actor_name(user: Any) -> str:
    if user is None:
        return ""
    profile = getattr(user, "profile", None)
    if profile is not None and profile.name:
        return profile.name
    return getattr(user, "email", None) or ""


def utc_z(value: Any) -> Optional[str]:
    if value is None:
        return None
    # Naive values are local server time. Render runs in UTC; a Windows dev
    # machine does not. Convert either way to an explicit UTC stamp.
    if getattr(value, "tzinfo", None) is None:
        value = value.astimezone()
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def log_care_event(
    db: Session,
    child_id: int,
    user: Any,
    kind: str,
    title: str,
    detail: str = "",
    share_id: Optional[int] = None,
    actor_name_override: Optional[str] = None,
) -> None:
    try:
        name = actor_name_override if actor_name_override is not None else actor_name(user)
        db.add(
            CareAccessEvent(
                child_id=child_id,
                actor_user_id=getattr(user, "id", None) if user is not None else None,
                actor_name=(name or "")[:120],
                share_id=share_id,
                kind=(kind or "")[:40],
                title=(title or "")[:160],
                detail=(detail or "")[:240],
                created_at=datetime.now(),
            )
        )
        db.commit()
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass


def user_avatar(db: Session, user_id: Optional[int]) -> Optional[str]:
    if not user_id:
        return None
    account: Any = db.query(User).filter(User.id == user_id).first()
    profile = account.profile if account else None
    if profile is None:
        return None
    from utils.file_handler import get_file_url

    return get_file_url(profile.avatar_url)
