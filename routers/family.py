"""Family members, invites, join requests and child photos.

Additive to routers/child.py: same /api/child prefix, included before it in
main.py so /family and /invite-requests are not caught by GET /{child_id}.
A family is the profile that owns the children; members are accepted invites.
"""
from datetime import datetime
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, File, Request, UploadFile, status
from fastapi.responses import JSONResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

from db.models import Child, Invitation, InviteRequest, Profile, User, get_db
from routers.child import child_dict, invitation_dict, require_editor, require_verified
from schemas.family import AvatarArt, InviteRequestApprove, InviteRequestCreate, LeaveFamily, MemberUpdate
from utils import rate_limit
from utils.art_ids import ART_IDS
from utils.auth import get_current_user
from utils.email_sender import send_invitation_email, send_join_request_email
from utils.errors import error_response, rate_limited_response
from utils.file_handler import delete_file, get_file_url
from utils.image_upload import PhotoError, store_photo
from utils.invites import (
    DEFAULT_AVATAR,
    INVITE_NOT_FOUND,
    INVITE_TTL,
    INVITE_USED,
    ROLE_ACCESS,
    accepted_member_invites,
    can_manage,
    family_role,
    find_invitation_by_code,
    invitation_state,
    mask_email,
    new_invite_code,
)
from utils.member_permissions import (
    compute_permission_overrides,
    effective_permissions,
    has_custom_permissions,
    owner_permissions,
)
from utils.care_events import utc_z
from utils.notify import notify_user, owner_user, safe_notify, user_by_email

router = APIRouter(prefix="/api/child")

PREVIEW_LIMIT = (30, 15 * 60)
REQUEST_IP_LIMIT = (5, 60 * 60)
REQUEST_EMAIL_LIMIT = (3, 60 * 60)
REQUEST_PARENT_LIMIT = (10, 24 * 60 * 60)


def _iso(value: Any) -> Optional[str]:
    return utc_z(value)


def _owner_dict(owner: Any) -> Dict[str, Any]:
    return {
        "member_id": None,
        "user_id": owner.user_id,
        "name": owner.name,
        "email": owner.user.email if owner.user else None,
        "role": "PARENT",
        "label": None,
        "access": "owner",
        "child_id": None,
        "is_owner": True,
        "avatar_url": get_file_url(owner.avatar_url),
        "avatar_art_id": owner.avatar_art_id,
        "joined_at": None,
        "permissions": owner_permissions(),
        "has_custom_permissions": False,
    }


def _member_dict(db: Session, invite: Any) -> Dict[str, Any]:
    account: Any = db.query(User).filter(func.lower(User.email) == (invite.email or "").lower()).first()
    profile = account.profile if account else None
    return {
        "member_id": invite.id,
        "user_id": account.id if account else None,
        "name": profile.name if profile else None,
        "email": invite.email,
        "role": invite.role.name if invite.role else None,
        "label": invite.label,
        "access": ROLE_ACCESS.get(invite.role, "external"),
        "child_id": invite.child_id,
        "is_owner": False,
        "avatar_url": get_file_url(profile.avatar_url) if profile else None,
        "avatar_art_id": profile.avatar_art_id if profile else None,
        "joined_at": _iso(invite.accepted_at),
        "permissions": effective_permissions(invite),
        "has_custom_permissions": has_custom_permissions(invite),
    }


def _request_dict(row: Any) -> Dict[str, Any]:
    return {
        "id": row.id,
        "requester_name": row.requester_name,
        "requester_email": row.requester_email,
        "created_at": _iso(row.created_at),
        "handled_at": _iso(row.handled_at),
        "outcome": row.outcome,
    }


def _managed_member(db: Session, user: Any, member_id: int) -> Any:
    invite: Any = db.query(Invitation).filter(
        Invitation.id == member_id,
        Invitation.is_accepted == True,  # noqa: E712
    ).first()
    if invite is None or not can_manage(family_role(db, user, invite.profile_id)):
        return None
    return invite


def _managed_invite(db: Session, user: Any, invitation_id: int) -> Any:
    invite: Any = db.query(Invitation).filter(Invitation.id == invitation_id).first()
    if invite is None or not can_manage(family_role(db, user, invite.profile_id)):
        return None
    return invite


def _drop_old_photo(path: Optional[str]) -> None:
    if path and path != DEFAULT_AVATAR:
        delete_file(path)


def _commit(db: Session) -> Optional[JSONResponse]:
    try:
        db.commit()
    except Exception:
        db.rollback()
        return error_response(status.HTTP_400_BAD_REQUEST, "Could not save that. Please try again.", "save_failed")
    return None


# ---------- family ----------

@router.get("/family", response_model=None)
def get_family(
    profile_id: Optional[int] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Members of a family with roles and photos. Parents also see pending invites."""
    require_verified(current_user)
    user: Any = current_user
    if profile_id is not None:
        target = profile_id
    else:
        target = user.profile.id
        owns_children = db.query(Child.id).filter(Child.profile_id == user.profile.id).first()
        if owns_children is None:
            joined: Any = (
                db.query(Invitation)
                .filter(
                    func.lower(Invitation.email) == (user.email or "").lower(),
                    Invitation.is_accepted == True,  # noqa: E712
                    Invitation.revoked_at == None,  # noqa: E711
                )
                .order_by(Invitation.id)
                .first()
            )
            if joined is not None:
                target = joined.profile_id
    role = family_role(db, user, target)
    owner: Any = db.query(Profile).filter(Profile.id == target).first()
    if role is None or owner is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Family not found", "family_not_found")

    owner_email = (owner.user.email if owner.user else "").lower()
    accepted = db.query(Invitation).filter(
        Invitation.profile_id == target,
        Invitation.is_accepted == True,  # noqa: E712
        Invitation.revoked_at == None,  # noqa: E711
    ).order_by(Invitation.id).all()
    members = [_owner_dict(owner)]
    members += [_member_dict(db, item) for item in accepted if (item.email or "").lower() != owner_email]
    children: Any = db.query(Child).filter(Child.profile_id == target).order_by(Child.id).all()
    body: Dict[str, Any] = {
        "profile_id": target,
        "my_role": role,
        "can_manage": can_manage(role),
        "members": members,
        "children": [
            {
                "id": child.id,
                "name": child.name,
                "avatar_url": get_file_url(child.avatar_url),
                "avatar_art_id": child.avatar_art_id,
            }
            for child in children
        ],
    }
    if can_manage(role):
        pending = db.query(Invitation).filter(
            Invitation.profile_id == target,
            Invitation.is_accepted == False,  # noqa: E712
        ).order_by(Invitation.id).all()
        body["pending_invites"] = [invitation_dict(item) for item in pending]
    return body


@router.patch("/family/members/{member_id}", response_model=None)
def update_member(
    member_id: int,
    data: MemberUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Change a member's role or label. Parents only."""
    require_verified(current_user)
    invite = _managed_member(db, current_user, member_id)
    if invite is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Member not found", "member_not_found")
    if data.role is None and data.label is None and data.permissions is None and not data.reset_permissions:
        return error_response(status.HTTP_400_BAD_REQUEST, "Nothing to change", "nothing_to_change")
    if data.role is not None:
        invite.role = data.role
    if data.label is not None:
        invite.label = data.label
    if data.reset_permissions:
        invite.permissions = None
    elif data.permissions is not None:
        invite.permissions = compute_permission_overrides(invite.role, invite.permissions, data.permissions)
    failed = _commit(db)
    if failed:
        return failed
    db.refresh(invite)
    member = user_by_email(db, invite.email)
    access_changed = data.role is not None or data.permissions is not None or data.reset_permissions
    if member is not None and access_changed:
        safe_notify(
            notify_user,
            db,
            member.id,
            category="guardian",
            kind="access_changed",
            title="Your access changed",
            body="A parent updated what you can see in this family.",
            href="/(tabs)/family",
            child_id=invite.child_id,
            actor_id=current_user.id,
            data={"member_id": invite.id},
        )
    return _member_dict(db, invite)


@router.delete("/family/members/{member_id}", response_model=None)
def remove_member(
    member_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Remove a person from the family. Parents only. The family's own parent cannot be removed."""
    require_verified(current_user)
    invite = _managed_member(db, current_user, member_id)
    if invite is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Member not found", "member_not_found")
    member = user_by_email(db, invite.email)
    child_id = invite.child_id
    for item in accepted_member_invites(db, invite.email or "", invite.profile_id):
        db.delete(item)
    failed = _commit(db)
    if failed:
        return failed
    if member is not None:
        safe_notify(
            notify_user,
            db,
            member.id,
            category="guardian",
            kind="access_removed",
            title="Access removed",
            body="You no longer have access to this family.",
            href="/(tabs)/family",
            child_id=child_id,
            actor_id=current_user.id,
        )
    return {"detail": "Member removed", "member_id": member_id}


@router.post("/family/leave", response_model=None)
def leave_family(
    data: LeaveFamily,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Leave a family you joined by invite."""
    require_verified(current_user)
    user: Any = current_user
    role = family_role(db, user, data.profile_id)
    if role is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Family not found", "family_not_found")
    if role == "owner":
        return error_response(
            status.HTTP_400_BAD_REQUEST,
            "You're the main parent of this family, so you can't leave it. A family always keeps one parent.",
            "owner_cannot_leave",
        )
    for item in accepted_member_invites(db, user.email, data.profile_id):
        db.delete(item)
    failed = _commit(db)
    if failed:
        return failed
    owner = owner_user(db, data.profile_id)
    if owner is not None:
        who = user.profile.name if user.profile and user.profile.name else user.email
        safe_notify(
            notify_user,
            db,
            owner.id,
            category="guardian",
            kind="member_left",
            title="Someone left",
            body=f"{who} left your family.",
            href="/(tabs)/family",
            actor_id=user.id,
        )
    return {"detail": "You left the family", "profile_id": data.profile_id}


# ---------- invites ----------

@router.get("/invitations/preview", response_model=None)
def preview_invitation(code: str, request: Request, db: Session = Depends(get_db)):
    """Public. What an invite is for, before the person signs in. Rate limited per IP."""
    result = rate_limit.hit(db, rate_limit.ip_key("invite_preview", rate_limit.client_ip(request)), *PREVIEW_LIMIT)
    if not result.allowed:
        return rate_limited_response(result.retry_after)
    invite: Any = find_invitation_by_code(db, code)
    if invite is None:
        return error_response(status.HTTP_404_NOT_FOUND, "We couldn't find that invite.", INVITE_NOT_FOUND)
    child_name = invite.child.name.split()[0] if invite.child and invite.child.name else None
    return {
        "state": invitation_state(invite),
        "inviter_name": invite.profile.name if invite.profile else None,
        "child_name": child_name,
        "role": invite.role.name if invite.role else None,
        "label": invite.label,
        "email_hint": mask_email(invite.email),
        "expires_at": _iso(invite.expires_at),
    }


@router.post("/invitations/{invitation_id}/resend", response_model=None)
def resend_invitation(
    invitation_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """New code, another 24 hours, and a fresh email. Works on expired or cancelled invites too."""
    require_verified(current_user)
    user: Any = current_user
    invite = _managed_invite(db, user, invitation_id)
    if invite is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Invitation not found", INVITE_NOT_FOUND)
    if invite.is_accepted:
        return error_response(status.HTTP_409_CONFLICT, "This invite has already been used.", INVITE_USED)
    invite.code = new_invite_code(db)
    invite.expires_at = datetime.now() + INVITE_TTL
    invite.revoked_at = None
    failed = _commit(db)
    if failed:
        return failed
    db.refresh(invite)
    sent = send_invitation_email(
        invite.email,
        invite.code,
        user.profile.name or user.email,
        invite.child.name if invite.child else None,
        invite.role,
    )
    body = invitation_dict(invite)
    body["detail"] = "Invitation sent" if sent else "Invitation updated, but the email could not be sent"
    return body


@router.post("/invitations/{invitation_id}/cancel", response_model=None)
def cancel_invitation(
    invitation_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Cancel a pending invite but keep it, so the link can say it was cancelled."""
    require_verified(current_user)
    invite = _managed_invite(db, current_user, invitation_id)
    if invite is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Invitation not found", INVITE_NOT_FOUND)
    if invite.is_accepted:
        return error_response(
            status.HTTP_409_CONFLICT, "This invite was already used. Remove the member instead.", INVITE_USED
        )
    if invite.revoked_at is None:
        invite.revoked_at = datetime.now()
        failed = _commit(db)
        if failed:
            return failed
        db.refresh(invite)
        invitee = user_by_email(db, invite.email)
        if invitee is not None:
            safe_notify(
                notify_user,
                db,
                invitee.id,
                category="guardian",
                kind="invite_cancelled",
                title="Invite cancelled",
                body="A family invite is no longer open.",
                href="/(tabs)/family",
                child_id=invite.child_id,
                actor_id=current_user.id,
            )
    body = invitation_dict(invite)
    body["detail"] = "Invitation cancelled"
    return body


# ---------- join requests ----------

@router.post("/invitations/request", status_code=status.HTTP_202_ACCEPTED, response_model=None)
def request_invitation(data: InviteRequestCreate, request: Request, db: Session = Depends(get_db)):
    """Public. Ask a parent to invite you. Same answer whether or not the parent has an account."""
    requester = str(data.requester_email).strip().lower()
    parent = str(data.parent_email).strip().lower()
    ip = rate_limit.client_ip(request)
    for key, (limit, window) in (
        (rate_limit.ip_key("invite_request", ip), REQUEST_IP_LIMIT),
        (rate_limit.email_key("invite_request", requester), REQUEST_EMAIL_LIMIT),
        (rate_limit.email_key("invite_request_parent", parent), REQUEST_PARENT_LIMIT),
    ):
        result = rate_limit.hit(db, key, limit, window)
        if not result.allowed:
            return rate_limited_response(result.retry_after)
    if requester == parent:
        return error_response(status.HTTP_400_BAD_REQUEST, "You can't send a request to yourself.", "same_email")

    existing = db.query(InviteRequest).filter(
        InviteRequest.requester_email == requester,
        InviteRequest.parent_email == parent,
        InviteRequest.handled_at == None,  # noqa: E711
    ).first()
    if existing is None:
        db.add(InviteRequest(requester_name=data.requester_name, requester_email=requester, parent_email=parent))
        failed = _commit(db)
        if failed:
            return failed
        parent_user = user_by_email(db, parent)
        if parent_user is not None:
            send_join_request_email(parent, data.requester_name, requester)
            safe_notify(
                notify_user,
                db,
                parent_user.id,
                category="guardian",
                kind="invite_request",
                title="Someone asked to join",
                body=f"{data.requester_name} asked to join your family.",
                href="/(tabs)/family",
                actor_id=None,
                data={"requester_email": requester},
            )
    return JSONResponse(
        {"detail": "If that parent uses Little Lights, we've sent them your request."},
        status_code=status.HTTP_202_ACCEPTED,
    )


@router.get("/invite-requests", response_model=None)
def list_invite_requests(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Requests waiting for this parent."""
    require_verified(current_user)
    user: Any = current_user
    rows = db.query(InviteRequest).filter(
        InviteRequest.parent_email == user.email.lower(),
        InviteRequest.handled_at == None,  # noqa: E711
    ).order_by(InviteRequest.created_at.desc(), InviteRequest.id.desc()).all()
    return {"requests": [_request_dict(row) for row in rows]}


def _open_request(db: Session, user: Any, request_id: int) -> Any:
    return db.query(InviteRequest).filter(
        InviteRequest.id == request_id,
        InviteRequest.parent_email == user.email.lower(),
    ).first()


@router.post("/invite-requests/{request_id}/approve", status_code=status.HTTP_201_CREATED, response_model=None)
def approve_invite_request(
    request_id: int,
    data: InviteRequestApprove,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Say yes: sends the person a normal 24-hour invite to this family."""
    require_verified(current_user)
    user: Any = current_user
    row = _open_request(db, user, request_id)
    if row is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Request not found", "request_not_found")
    if row.handled_at is not None:
        return error_response(status.HTTP_409_CONFLICT, "This request was already answered.", "request_handled")
    child: Any = None
    if data.child_id is not None:
        child = db.query(Child).filter(Child.id == data.child_id).first()
        if child is None or child.profile_id != user.profile.id:
            return error_response(status.HTTP_404_NOT_FOUND, "Child not found", "child_not_found")
    pending = [
        item for item in db.query(Invitation).filter(
            Invitation.profile_id == user.profile.id,
            func.lower(Invitation.email) == row.requester_email,
            Invitation.is_accepted == False,  # noqa: E712
        ).all()
        if invitation_state(item) == "pending"
    ]
    if pending:
        return error_response(
            status.HTTP_409_CONFLICT, "An invite is already waiting for this email.", "invite_pending"
        )
    invite: Any = Invitation(
        profile_id=user.profile.id,
        child_id=data.child_id,
        email=row.requester_email,
        code=new_invite_code(db),
        role=data.role,
        label=data.label or row.requester_name,
        expires_at=datetime.now() + INVITE_TTL,
    )
    db.add(invite)
    row.handled_at = datetime.now()
    row.outcome = "approved"
    row.handled_by = user.id
    failed = _commit(db)
    if failed:
        return failed
    db.refresh(invite)
    db.refresh(row)
    sent = send_invitation_email(
        invite.email, invite.code, user.profile.name or user.email, child.name if child else None, invite.role
    )
    invitee = user_by_email(db, invite.email)
    if invitee is not None:
        safe_notify(
            notify_user,
            db,
            invitee.id,
            category="guardian",
            kind="invite_received",
            title="You're invited",
            body="A parent approved your request to join.",
            href=f"/i/{invite.code}",
            child_id=invite.child_id,
            actor_id=user.id,
            data={"invitation_id": invite.id, "code": invite.code},
        )
    return JSONResponse(
        {
            "request": _request_dict(row),
            "invitation": invitation_dict(invite),
            "detail": "Invitation sent" if sent else "Invitation created, but the email could not be sent",
        },
        status_code=status.HTTP_201_CREATED,
    )


@router.post("/invite-requests/{request_id}/decline", response_model=None)
def decline_invite_request(
    request_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    user: Any = current_user
    row = _open_request(db, user, request_id)
    if row is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Request not found", "request_not_found")
    if row.handled_at is not None:
        return error_response(status.HTTP_409_CONFLICT, "This request was already answered.", "request_handled")
    row.handled_at = datetime.now()
    row.outcome = "declined"
    row.handled_by = user.id
    failed = _commit(db)
    if failed:
        return failed
    db.refresh(row)
    requester = user_by_email(db, row.requester_email)
    if requester is not None:
        safe_notify(
            notify_user,
            db,
            requester.id,
            category="guardian",
            kind="invite_declined",
            title="Join request declined",
            body="A parent declined your request to join.",
            href="/(tabs)/family",
            actor_id=user.id,
        )
    return _request_dict(row)


# ---------- child photo ----------

def _editable_child(db: Session, user: Any, child_id: int) -> Any:
    child: Any = db.query(Child).filter(Child.id == child_id).first()
    if child is None:
        return None, None
    return child, require_editor(db, user, child)


@router.post("/{child_id}/avatar", response_model=None)
async def upload_child_avatar(
    child_id: int,
    avatar_file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Upload a child's photo (JPEG, PNG or WebP, up to 8 MB). Stored square, without EXIF."""
    require_verified(current_user)
    child, access = _editable_child(db, current_user, child_id)
    if child is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Child not found", "child_not_found")
    try:
        stored = await store_photo(avatar_file)
    except PhotoError as exc:
        return error_response(exc.status_code, exc.detail, exc.code)
    old = child.avatar_url
    child.avatar_url = stored
    child.avatar_art_id = None
    failed = _commit(db)
    if failed:
        delete_file(stored)
        return failed
    _drop_old_photo(old)
    db.refresh(child)
    return child_dict(child, access)


@router.delete("/{child_id}/avatar", response_model=None)
def remove_child_avatar(
    child_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Remove the child's photo or drawing. They go back to the default picture."""
    require_verified(current_user)
    child, access = _editable_child(db, current_user, child_id)
    if child is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Child not found", "child_not_found")
    old = child.avatar_url
    child.avatar_url = DEFAULT_AVATAR
    child.avatar_art_id = None
    failed = _commit(db)
    if failed:
        return failed
    _drop_old_photo(old)
    db.refresh(child)
    return child_dict(child, access)


@router.put("/{child_id}/avatar/art", response_model=None)
def set_child_avatar_art(
    child_id: int,
    data: AvatarArt,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Pick a built-in drawing instead of a photo."""
    require_verified(current_user)
    if data.art_id not in ART_IDS:
        return error_response(status.HTTP_400_BAD_REQUEST, "That picture isn't one of ours.", "unknown_art_id")
    child, access = _editable_child(db, current_user, child_id)
    if child is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Child not found", "child_not_found")
    old = child.avatar_url
    child.avatar_url = DEFAULT_AVATAR
    child.avatar_art_id = data.art_id
    failed = _commit(db)
    if failed:
        return failed
    _drop_old_photo(old)
    db.refresh(child)
    return child_dict(child, access)
