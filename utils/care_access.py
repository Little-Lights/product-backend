"""Care roles for a child. Additive to routers/child.py::access_level, which is unchanged.

owner is the profile the child belongs to. Everyone else needs an accepted invite
for that family or that child:
  PARENT -> parent
  GUARDIAN, FAMILY, CARER -> carer
  THERAPIST, SCHOOL -> therapist
Carers can view Care and log medicines. Therapists can view Care basics.
Only owner and parent can edit Medical, Lighthouse and Documents.
"""
from typing import Any, Optional, Tuple, Union

from fastapi.responses import JSONResponse
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from db.models import Child, Invitation, RoleType
from utils.errors import error_response
from utils.member_permissions import require_member_permission

CARE_VIEWERS = ("owner", "parent", "carer", "therapist")
CARE_EDITORS = ("owner", "parent")
MEDICINE_LOGGERS = ("owner", "parent", "carer")

_INVITE_CARE_ROLE = {
    RoleType.PARENT: "parent",
    RoleType.GUARDIAN: "carer",
    RoleType.FAMILY: "carer",
    RoleType.CARER: "carer",
    RoleType.EXTERNAL_ACCESS: "carer",
    RoleType.THERAPIST: "therapist",
    RoleType.SCHOOL: "therapist",
}
_ROLE_RANK = {"parent": 3, "carer": 2, "therapist": 1}


def _accepted_invites(db: Session, user: Any, child: Any) -> list:
    return db.query(Invitation).filter(
        func.lower(Invitation.email) == (user.email or "").lower(),
        Invitation.is_accepted == True,  # noqa: E712
        Invitation.revoked_at == None,  # noqa: E711
        Invitation.profile_id == child.profile_id,
        or_(Invitation.child_id == None, Invitation.child_id == child.id),  # noqa: E711
    ).all()


def care_role(db: Session, user: Any, child: Any) -> Optional[str]:
    """owner, parent, carer, therapist, or None when this user cannot see Care for the child."""
    if user.profile is not None and child.profile_id == user.profile.id:
        return "owner"
    best: Optional[str] = None
    best_rank = 0
    for invite in _accepted_invites(db, user, child):
        mapped = _INVITE_CARE_ROLE.get(invite.role)
        rank = _ROLE_RANK.get(mapped or "", 0)
        if mapped is not None and rank > best_rank:
            best = mapped
            best_rank = rank
    return best


def can_edit_care(role: Optional[str]) -> bool:
    return role in CARE_EDITORS


def can_log_medicines(role: Optional[str]) -> bool:
    return role in MEDICINE_LOGGERS


def require_care_editor(role: Optional[str]) -> Optional[JSONResponse]:
    if not can_edit_care(role):
        return error_response(403, "Only parents can edit this", "forbidden")
    return None


def require_care_child(
    db: Session, user: Any, child_id: int, permission: Optional[str] = None
) -> Union[Tuple[Any, str], JSONResponse]:
    """(child, role) when this user can see Care for the child, else 404/403."""
    child: Any = db.query(Child).filter(Child.id == child_id).first()
    role = care_role(db, user, child) if child is not None else None
    if child is None or role is None:
        return error_response(404, "Child not found", "child_not_found")
    if permission is not None:
        denied = require_member_permission(db, user, child, permission)
        if denied is not None:
            return denied
    return child, role

