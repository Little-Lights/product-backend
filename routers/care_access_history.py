"""Who can see this child's Care, and a recent activity feed. Parents only."""
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple, Union

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from db.models import (
    CareAccessEvent,
    CareDoseLog,
    CareMedicine,
    CareShareLink,
    Invitation,
    Profile,
    User,
    _now,
    get_db,
)
from routers.child import require_verified
from utils.auth import get_current_user
from utils.care_access import require_care_child, require_care_editor
from utils.care_events import user_avatar, utc_z
from utils.errors import error_response
from utils.file_handler import get_file_url
from utils.invites import ROLE_ACCESS

router = APIRouter(prefix="/api/care/children/{child_id}/access-history")

ACTIVITY_LIMIT = 50

ACCESS_LABELS = {
    "parent": "Parent",
    "guardian": "Can help with care",
    "external": "Limited access",
    "owner": "Parent",
}


def _iso(value: Any) -> Optional[str]:
    return value.isoformat() if value else None


def _is_active_share(row: Any, at: Any = None) -> bool:
    moment = at or _now()
    if row.revoked_at is not None:
        return False
    if row.expires_at is not None and row.expires_at <= moment:
        return False
    return True


def _share_status(row: Any) -> str:
    views = row.view_count or 0
    if not views:
        return "Not opened yet"
    if views == 1:
        return "Viewed once"
    return f"Viewed {views} times"


def _parents_only(db: Session, user: Any, child_id: int) -> Union[Tuple[Any, str], JSONResponse]:
    loaded = require_care_child(db, user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, role = loaded
    denied = require_care_editor(role)
    if denied:
        return denied
    return child, role


def _member_for_invite(db: Session, invite: Any) -> Dict[str, Any]:
    account: Any = db.query(User).filter(func.lower(User.email) == (invite.email or "").lower()).first()
    profile = account.profile if account else None
    access = ROLE_ACCESS.get(invite.role, "external")
    return {
        "type": "member",
        "member_id": invite.id,
        "name": (profile.name if profile and profile.name else None) or invite.email,
        "role": invite.role.name if invite.role else None,
        "label": invite.label,
        "avatar_url": get_file_url(profile.avatar_url) if profile else None,
        "avatar_art_id": profile.avatar_art_id if profile else None,
        "access_label": ACCESS_LABELS.get(access, "Limited access"),
    }


def _activity_sort_key(item: Dict[str, Any]) -> tuple:
    stamp = item.get("_sort") or datetime.min
    return (stamp, item.get("id") or 0)


@router.get("", response_model=None)
def get_access_history(
    child_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    loaded = _parents_only(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, _role = loaded
    now = _now()

    shares: Any = (
        db.query(CareShareLink)
        .filter(CareShareLink.child_id == child.id)
        .order_by(CareShareLink.created_at.desc(), CareShareLink.id.desc())
        .all()
    )
    active_links: List[Dict[str, Any]] = []
    for row in shares:
        if not _is_active_share(row, now):
            continue
        active_links.append({
            "type": "share",
            "id": row.id,
            "recipient": row.recipient,
            "status_label": _share_status(row),
            "view_count": row.view_count or 0,
            "expires_at": _iso(row.expires_at),
            "can_revoke": True,
        })

    owner: Any = db.query(Profile).filter(Profile.id == child.profile_id).first()
    owner_email = (owner.user.email if owner and owner.user else "").lower()
    invites: Any = db.query(Invitation).filter(
        Invitation.profile_id == child.profile_id,
        Invitation.is_accepted == True,  # noqa: E712
        Invitation.revoked_at == None,  # noqa: E711
        or_(Invitation.child_id == None, Invitation.child_id == child.id),  # noqa: E711
    ).order_by(Invitation.id).all()
    for invite in invites:
        if (invite.email or "").lower() == owner_email:
            continue
        active_links.append(_member_for_invite(db, invite))

    events: List[Dict[str, Any]] = []
    logged_revoke_ids = set()
    logged_expiry_ids = set()
    for row in (
        db.query(CareAccessEvent)
        .filter(CareAccessEvent.child_id == child.id)
        .order_by(CareAccessEvent.created_at.desc(), CareAccessEvent.id.desc())
        .limit(ACTIVITY_LIMIT * 2)
        .all()
    ):
        if row.kind == "share_revoked" and row.share_id:
            logged_revoke_ids.add(row.share_id)
        if row.kind == "share_expired" and row.share_id:
            logged_expiry_ids.add(row.share_id)
        events.append({
            "id": row.id,
            "kind": row.kind,
            "title": row.title,
            "detail": row.detail or "",
            "actor_name": row.actor_name or "",
            "actor_avatar": user_avatar(db, row.actor_user_id),
            "created_at": utc_z(row.created_at),
            "_sort": row.created_at or datetime.min,
        })

    medicines = {
        item.id: item
        for item in db.query(CareMedicine).filter(CareMedicine.child_id == child.id).all()
    }
    for row in (
        db.query(CareDoseLog)
        .filter(CareDoseLog.child_id == child.id)
        .order_by(CareDoseLog.logged_at.desc(), CareDoseLog.id.desc())
        .limit(ACTIVITY_LIMIT)
        .all()
    ):
        medicine = medicines.get(row.medicine_id)
        med_name = medicine.name if medicine is not None else "a medicine"
        who = row.logged_by_name or "Someone"
        events.append({
            "id": f"dose-{row.id}",
            "kind": "dose_logged",
            "title": f"{who} logged {med_name}",
            "detail": row.dose or "",
            "actor_name": who,
            "actor_avatar": user_avatar(db, row.logged_by_id),
            "created_at": utc_z(row.logged_at or row.created_at),
            "_sort": row.logged_at or row.created_at or datetime.min,
        })

    for row in shares:
        if row.revoked_at is not None and row.id not in logged_revoke_ids:
            events.append({
                "id": f"revoke-{row.id}",
                "kind": "share_revoked",
                "title": f"Share link for {row.recipient} turned off",
                "detail": "",
                "actor_name": row.created_by_name or "",
                "actor_avatar": user_avatar(db, row.created_by_id),
                "created_at": utc_z(row.revoked_at),
                "_sort": row.revoked_at,
            })
        elif (
            row.revoked_at is None
            and row.expires_at is not None
            and row.expires_at <= now
            and row.id not in logged_expiry_ids
        ):
            events.append({
                "id": f"expire-{row.id}",
                "kind": "share_expired",
                "title": f"Share link for {row.recipient} expired",
                "detail": "",
                "actor_name": row.created_by_name or "",
                "actor_avatar": user_avatar(db, row.created_by_id),
                "created_at": utc_z(row.expires_at),
                "_sort": row.expires_at,
            })

    events.sort(key=_activity_sort_key, reverse=True)
    recent = []
    for item in events[:ACTIVITY_LIMIT]:
        item.pop("_sort", None)
        recent.append(item)

    return {
        "active_count": len(active_links),
        "active_links": active_links,
        "recent_activity": recent,
    }
