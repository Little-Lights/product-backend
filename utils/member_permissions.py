"""Per-member family permission defaults, overrides, and enforcement helpers.

Permission keys match the switches shown in the mobile app's family member screen:
- day:       child's daily schedule, routines, reminders, and ticking items off
- wins:      little wins, Journey milestones, and cheers
- notes:     home notes, care notes, and observations
- passport:  Child Passport (Lighthouse, calm/seizure plans, medicines, food, medical history)
- documents: medical documents and reports
"""
from typing import Any, Dict, Mapping, Optional

from fastapi.responses import JSONResponse
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from db.models import Invitation, RoleType
from utils.errors import error_response

PERMISSION_KEYS = ("day", "wins", "notes", "passport", "documents")

_ALL_TRUE: Dict[str, bool] = {key: True for key in PERMISSION_KEYS}

_ROLE_DEFAULTS: Dict[RoleType, Dict[str, bool]] = {
    RoleType.PARENT: {"day": True, "wins": True, "notes": True, "passport": True, "documents": True},
    RoleType.THERAPIST: {"day": False, "wins": False, "notes": True, "passport": True, "documents": False},
    RoleType.SCHOOL: {"day": True, "wins": False, "notes": True, "passport": False, "documents": False},
    RoleType.GUARDIAN: {"day": True, "wins": True, "notes": True, "passport": True, "documents": False},
    RoleType.FAMILY: {"day": True, "wins": True, "notes": True, "passport": True, "documents": False},
    RoleType.CARER: {"day": True, "wins": True, "notes": True, "passport": True, "documents": False},
    RoleType.EXTERNAL_ACCESS: {"day": True, "wins": True, "notes": True, "passport": True, "documents": False},
}

_FALLBACK_DEFAULTS: Dict[str, bool] = {
    "day": True,
    "wins": True,
    "notes": True,
    "passport": True,
    "documents": False,
}


def owner_permissions() -> Dict[str, bool]:
    return dict(_ALL_TRUE)


def role_default_permissions(role: Optional[RoleType]) -> Dict[str, bool]:
    if role is None:
        return dict(_FALLBACK_DEFAULTS)
    return dict(_ROLE_DEFAULTS.get(role, _FALLBACK_DEFAULTS))


def effective_permissions(invite: Any) -> Dict[str, bool]:
    """Role defaults merged with any per-member boolean overrides stored on the invitation."""
    result = role_default_permissions(getattr(invite, "role", None))
    raw = getattr(invite, "permissions", None)
    if isinstance(raw, Mapping):
        for key in PERMISSION_KEYS:
            value = raw.get(key)
            if isinstance(value, bool):
                result[key] = value
    return result


def has_custom_permissions(invite: Any) -> bool:
    """True when this member's effective permissions differ from their role defaults."""
    return effective_permissions(invite) != role_default_permissions(getattr(invite, "role", None))


def compute_permission_overrides(
    role: Optional[RoleType],
    current: Optional[Mapping[str, Any]],
    updates: Mapping[str, bool],
) -> Optional[Dict[str, bool]]:
    """Apply partial updates onto current effective permissions and return only diffs vs role defaults.

    Returns None when the resulting permissions match the role defaults exactly.
    """
    defaults = role_default_permissions(role)
    merged = dict(defaults)
    if isinstance(current, Mapping):
        for key in PERMISSION_KEYS:
            value = current.get(key)
            if isinstance(value, bool):
                merged[key] = value
    for key, value in updates.items():
        if key in PERMISSION_KEYS and isinstance(value, bool):
            merged[key] = value
    diff = {key: merged[key] for key in PERMISSION_KEYS if merged[key] != defaults[key]}
    return diff or None


def member_has_permission(db: Session, user: Any, child: Any, key: str) -> bool:
    """Check whether user has permission 'key' for 'child'. Owners always have full access."""
    if key not in PERMISSION_KEYS:
        return False
    if user.profile is not None and child.profile_id == user.profile.id:
        return True
    invites = db.query(Invitation).filter(
        func.lower(Invitation.email) == (user.email or "").lower(),
        Invitation.is_accepted == True,  # noqa: E712
        Invitation.revoked_at == None,  # noqa: E711
        Invitation.profile_id == child.profile_id,
        or_(Invitation.child_id == None, Invitation.child_id == child.id),  # noqa: E711
    ).all()
    if not invites:
        return False
    return any(effective_permissions(invite).get(key, False) for invite in invites)


def require_member_permission(db: Session, user: Any, child: Any, key: str) -> Optional[JSONResponse]:
    """Return a 403 JSONResponse when an invited member does not have 'key', else None."""
    if member_has_permission(db, user, child, key):
        return None
    return error_response(
        403,
        "You do not have access to this section for this child.",
        "permission_denied",
    )
