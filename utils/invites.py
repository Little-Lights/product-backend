"""Invite helpers shared by the family routes, the old accept route and email sign-in."""
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from db.models import Invitation, RoleType

INVITE_TTL = timedelta(hours=24)
DEFAULT_AVATAR = "media/images/default.jpeg"

INVITE_NOT_FOUND = "invite_not_found"
INVITE_USED = "invite_used"
INVITE_EXPIRED = "invite_expired"
INVITE_CANCELLED = "invite_cancelled"
INVITE_WRONG_EMAIL = "invite_wrong_email"

# What each role can do with a child, in main's three words.
ROLE_ACCESS: Dict[Any, str] = {
    RoleType.PARENT: "parent",
    RoleType.GUARDIAN: "guardian",
    RoleType.FAMILY: "guardian",
    RoleType.CARER: "guardian",
    RoleType.EXTERNAL_ACCESS: "external",
    RoleType.THERAPIST: "external",
    RoleType.SCHOOL: "external",
}


@dataclass
class InviteProblem:
    status_code: int
    code: str
    detail: str


def invitation_state(invitation: Any, now: Optional[datetime] = None) -> str:
    """pending, accepted, cancelled or expired. Invites made before expiry existed never expire."""
    now = now or datetime.now()
    if invitation.is_accepted:
        return "accepted"
    if invitation.revoked_at is not None:
        return "cancelled"
    if invitation.expires_at is not None and invitation.expires_at <= now:
        return "expired"
    return "pending"


def invitation_problem(invitation: Any, email: Optional[str] = None) -> Optional[InviteProblem]:
    state = invitation_state(invitation)
    if state == "accepted":
        return InviteProblem(409, INVITE_USED, "This invite has already been used.")
    if state == "cancelled":
        return InviteProblem(410, INVITE_CANCELLED, "This invite was cancelled. Ask the parent for a new one.")
    if state == "expired":
        return InviteProblem(
            410, INVITE_EXPIRED, "This invite has run out. Invites last 24 hours, so ask the parent to send it again."
        )
    if email is not None and (invitation.email or "").strip().lower() != email.strip().lower():
        return InviteProblem(403, INVITE_WRONG_EMAIL, "This invite was sent to a different email.")
    return None


def normalize_invite_code(raw: Optional[str]) -> str:
    """Uppercase and drop spaces/dashes, then restore LL-XXXX for new codes."""
    compact = re.sub(r"[\s\-]", "", (raw or "")).upper()
    if re.fullmatch(r"LL\d{4}", compact):
        return f"LL-{compact[2:]}"
    return compact


def find_invitation_by_code(db: Session, raw: Optional[str]) -> Any:
    canonical = normalize_invite_code(raw)
    if not canonical:
        return None
    invite = (
        db.query(Invitation)
        .filter(Invitation.code == canonical)
        .order_by(Invitation.id.desc())
        .first()
    )
    if invite is not None:
        return invite
    stripped = (raw or "").strip()
    if stripped and stripped != canonical:
        return (
            db.query(Invitation)
            .filter(Invitation.code == stripped)
            .order_by(Invitation.id.desc())
            .first()
        )
    return None


def new_invite_code(db: Session) -> str:
    while True:
        code = f"LL-{secrets.randbelow(10000):04d}"
        if db.query(Invitation.id).filter(Invitation.code == code).first() is None:
            return code


def mask_email(email: Optional[str]) -> str:
    local, _, domain = (email or "").partition("@")
    if not domain:
        return ""
    return f"{local[:1]}***@{domain}"


def accepted_member_invites(db: Session, email: str, profile_id: int) -> List[Any]:
    return db.query(Invitation).filter(
        Invitation.profile_id == profile_id,
        func.lower(Invitation.email) == email.lower(),
        Invitation.is_accepted == True,  # noqa: E712
        Invitation.revoked_at == None,  # noqa: E711
    ).all()


def family_role(db: Session, user: Any, profile_id: int) -> Optional[str]:
    """owner for the profile that owns the family, else the best accepted role name, else None."""
    if user.profile is not None and user.profile.id == profile_id:
        return "owner"
    invites = accepted_member_invites(db, user.email, profile_id)
    if not invites:
        return None
    if any(item.role == RoleType.PARENT and item.child_id is None for item in invites):
        return "PARENT"
    roles = sorted(item.role for item in invites if item.role is not None)
    return roles[0].name if roles else None


def can_manage(role: Optional[str]) -> bool:
    return role in ("owner", "PARENT")
