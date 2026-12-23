from fastapi import APIRouter, Depends, HTTPException, status, UploadFile, File, Form
from sqlalchemy.orm import Session
from sqlalchemy import func, or_
from datetime import datetime
import json

from db.models import get_db, User, Child, Invitation, RoleType, GenderType
from schemas.child import ChildCreate, InvitationCreate, InvitationAccept
from utils.auth import get_current_user
from utils.file_handler import save_image, delete_file, get_file_url
from utils.email_sender import send_invitation_email
from utils.email_templates import invite_link
from utils.invites import (
    INVITE_TTL,
    can_manage,
    family_role,
    find_invitation_by_code,
    invitation_problem,
    invitation_state,
    new_invite_code,
)
from utils.notify import notify_user, owner_user, safe_notify, user_by_email
from fastapi.responses import JSONResponse

router = APIRouter(prefix="/api/child")


def require_verified(user: User):
    if not user.is_verified:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account not verified"
        )


def accepted_invites(db: Session, user: User, child: Child):
    return db.query(Invitation).filter(
        func.lower(Invitation.email) == user.email.lower(),
        Invitation.is_accepted == True,
        Invitation.revoked_at == None,
        Invitation.profile_id == child.profile_id,
        or_(Invitation.child_id == None, Invitation.child_id == child.id),
    ).all()


def access_level(db: Session, user: User, child: Child):
    """owner is the profile the child belongs to. Other access comes from an accepted invite."""
    if user.profile and child.profile_id == user.profile.id:
        return "owner"

    invites = accepted_invites(db, user, child)
    roles = {invite.role for invite in invites}
    if RoleType.PARENT in roles:
        return "parent"
    if roles & {RoleType.GUARDIAN, RoleType.FAMILY, RoleType.CARER}:
        return "guardian"
    if roles & {RoleType.EXTERNAL_ACCESS, RoleType.THERAPIST, RoleType.SCHOOL}:
        return "external"
    return None


def require_access(db: Session, user: User, child: Child):
    access = access_level(db, user, child)
    if not access:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Child not found")
    return access


def require_editor(db: Session, user: User, child: Child):
    access = require_access(db, user, child)
    if access not in ("owner", "parent"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You cannot edit this child"
        )
    return access


def child_dict(child: Child, access: str):
    return {
        "id": child.id,
        "profile_id": child.profile_id,
        "name": child.name,
        "gender": child.gender.name if child.gender else None,
        "birth_date": child.birth_date.isoformat() if child.birth_date else None,
        "age": child.age,
        "points": child.points,
        "avatar_url": get_file_url(child.avatar_url),
        "categories": child.categories,
        "personalization_questions": child.personalization_questions,
        "badges": child.badges,
        "pronouns": child.pronouns,
        "calls_you": child.calls_you,
        "story": child.story,
        "story_note": child.story_note,
        "loves": child.loves,
        "communication": child.communication,
        "communication_note": child.communication_note,
        "access": access,
    }


def invitation_dict(invitation: Invitation):
    code = invitation.code
    return {
        "id": invitation.id,
        "profile_id": invitation.profile_id,
        "child_id": invitation.child_id,
        "email": invitation.email,
        "role": invitation.role.name if invitation.role else None,
        "is_accepted": invitation.is_accepted,
        "created_at": invitation.created_at.isoformat() if invitation.created_at else None,
        "code": code,
        "label": invitation.label,
        "state": invitation_state(invitation),
        "expires_at": invitation.expires_at.isoformat() if invitation.expires_at else None,
        "revoked_at": invitation.revoked_at.isoformat() if invitation.revoked_at else None,
        "accepted_at": invitation.accepted_at.isoformat() if invitation.accepted_at else None,
        "link": invite_link(code) if code else None,
    }


@router.post("/")
def create_child(
    data: ChildCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    child = Child(
        profile_id=current_user.profile.id,
        name=data.name,
        gender=data.gender,
        birth_date=data.birth_date,
        categories=[category.value for category in data.categories] if data.categories else [],
        personalization_questions=data.personalization_questions,
    )
    db.add(child)
    try:
        db.commit()
        db.refresh(child)
        return JSONResponse(child_dict(child, "owner"), status_code=status.HTTP_201_CREATED)
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/")
def list_children(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    return {"children": [child_dict(child, access_level(db, current_user, child)) for child in visible_children(db, current_user)]}


def visible_children(db: Session, user: User):
    children = []
    seen = set()

    owned = db.query(Child).filter(Child.profile_id == user.profile.id).all()
    for child in owned:
        seen.add(child.id)
        children.append(child)

    invites = db.query(Invitation).filter(
        func.lower(Invitation.email) == user.email.lower(),
        Invitation.is_accepted == True,
        Invitation.revoked_at == None,
    ).all()
    for invite in invites:
        if invite.child_id:
            shared = db.query(Child).filter(Child.id == invite.child_id).first()
            shared_children = [shared] if shared else []
        else:
            shared_children = db.query(Child).filter(Child.profile_id == invite.profile_id).all()
        for child in shared_children:
            if not child or child.id in seen:
                continue
            seen.add(child.id)
            children.append(child)
    return children


@router.get("/leaderboard")
def get_leaderboard(
    limit: int = 10,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Rank the children this account can see, by points."""
    require_verified(current_user)
    if limit < 1 or limit > 100:
        raise HTTPException(status_code=400, detail="limit must be between 1 and 100")

    ranked = sorted(visible_children(db, current_user), key=lambda child: child.points or 0, reverse=True)
    leaderboard = []
    for index, child in enumerate(ranked[:limit]):
        leaderboard.append({
            "rank": index + 1,
            "child_id": child.id,
            "name": child.name,
            "avatar_url": get_file_url(child.avatar_url),
            "points": child.points,
        })
    return {"leaderboard": leaderboard}


@router.get("/invitations")
def list_invitations(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    sent = db.query(Invitation).filter(Invitation.profile_id == current_user.profile.id).all()
    received = db.query(Invitation).filter(func.lower(Invitation.email) == current_user.email.lower()).all()
    return {
        "sent": [invitation_dict(item) for item in sent],
        "received": [invitation_dict(item) for item in received],
    }


@router.post("/invitations")
def create_invitation(
    data: InvitationCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    if data.email.lower() == current_user.email.lower():
        raise HTTPException(status_code=400, detail="You cannot invite yourself")

    child = None
    family_profile_id = current_user.profile.id
    if data.child_id:
        child = db.query(Child).filter(Child.id == data.child_id).first()
        if not child or not can_manage(family_role(db, current_user, child.profile_id)):
            raise HTTPException(status_code=404, detail="Child not found")
        family_profile_id = child.profile_id
    else:
        owns_children = db.query(Child.id).filter(Child.profile_id == current_user.profile.id).first()
        if owns_children is None:
            joined = (
                db.query(Invitation)
                .filter(
                    func.lower(Invitation.email) == current_user.email.lower(),
                    Invitation.is_accepted == True,
                    Invitation.revoked_at == None,
                )
                .order_by(Invitation.id)
                .first()
            )
            if joined is not None:
                family_profile_id = joined.profile_id
        if not can_manage(family_role(db, current_user, family_profile_id)):
            raise HTTPException(status_code=403, detail="You cannot invite people to this family")

    pending = [
        item
        for item in db.query(Invitation).filter(
            Invitation.profile_id == family_profile_id,
            func.lower(Invitation.email) == data.email.lower(),
            Invitation.child_id == data.child_id,
            Invitation.is_accepted == False,
        ).all()
        if invitation_state(item) == "pending"
    ]
    if pending:
        raise HTTPException(status_code=400, detail="An invitation is already pending for this email")

    code = new_invite_code(db)
    label = (data.label or "").strip() or None

    invitation = Invitation(
        profile_id=family_profile_id,
        child_id=data.child_id,
        email=data.email.lower(),
        code=code,
        role=data.role,
        label=label,
        expires_at=datetime.now() + INVITE_TTL,
    )
    db.add(invitation)
    try:
        db.commit()
        db.refresh(invitation)
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))

    sent = send_invitation_email(
        data.email,
        code,
        current_user.profile.name or current_user.email,
        child.name if child else None,
    )
    invitee = user_by_email(db, data.email)
    if invitee is not None:
        child_name = child.name.split()[0] if child and child.name else "a child"
        safe_notify(
            notify_user,
            db,
            invitee.id,
            category="guardian",
            kind="invite_received",
            title="You're invited",
            body=f"{current_user.profile.name or 'A parent'} invited you to help with {child_name}.",
            href=f"/i/{invitation.code}",
            child_id=child.id if child else None,
            actor_id=current_user.id,
            data={"invitation_id": invitation.id, "code": invitation.code},
        )
    body = invitation_dict(invitation)
    body["detail"] = "Invitation sent" if sent else "Invitation created, but the email could not be sent"
    return JSONResponse(body, status_code=status.HTTP_201_CREATED)


@router.post("/invitations/accept")
def accept_invitation(
    data: InvitationAccept,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    invitation = find_invitation_by_code(db, data.code)
    if not invitation:
        raise HTTPException(status_code=404, detail="Invitation not found")
    if invitation.email.lower() != current_user.email.lower():
        raise HTTPException(status_code=400, detail="This invitation was sent to a different email")

    already = bool(invitation.is_accepted)
    if already:
        body = invitation_dict(invitation)
        body["child_id"] = invitation.child_id
        body["role"] = invitation.role.name if invitation.role else None
        body["profile_id"] = invitation.profile_id
        return body

    problem = invitation_problem(invitation, current_user.email)
    if problem is not None:
        raise HTTPException(status_code=problem.status_code, detail=problem.detail)

    invitation.is_accepted = True
    invitation.accepted_at = datetime.now()
    try:
        db.commit()
        db.refresh(invitation)
        owner = owner_user(db, invitation.profile_id)
        if owner is not None:
            who = current_user.profile.name or current_user.email
            safe_notify(
                notify_user,
                db,
                owner.id,
                category="guardian",
                kind="invite_accepted",
                title="Invite accepted",
                body=f"{who} joined your family.",
                href="/(tabs)/family",
                child_id=invitation.child_id,
                actor_id=current_user.id,
                data={"invitation_id": invitation.id},
            )
        body = invitation_dict(invitation)
        body["child_id"] = invitation.child_id
        body["role"] = invitation.role.name if invitation.role else None
        body["profile_id"] = invitation.profile_id
        return body
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/invitations/{invitation_id}")
def revoke_invitation(
    invitation_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    invitation = db.query(Invitation).filter(Invitation.id == invitation_id).first()
    if not invitation or invitation.profile_id != current_user.profile.id:
        raise HTTPException(status_code=404, detail="Invitation not found")
    if invitation.is_accepted:
        raise HTTPException(status_code=409, detail="Remove the member instead")
    db.delete(invitation)
    db.commit()
    return {"detail": "Invitation revoked"}


@router.get("/{child_id}/people")
def get_child_people(
    child_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """The owning parent plus accepted parents and guardians for this child."""
    require_verified(current_user)
    child = db.query(Child).filter(Child.id == child_id).first()
    if not child:
        raise HTTPException(status_code=404, detail="Child not found")
    require_access(db, current_user, child)

    owner = child.profile
    people = [{
        "user_id": owner.user_id,
        "name": owner.name,
        "email": owner.user.email,
        "role": "PARENT",
        "access": "owner",
        "avatar_url": get_file_url(owner.avatar_url),
    }]

    invites = db.query(Invitation).filter(
        Invitation.profile_id == child.profile_id,
        Invitation.is_accepted == True,
        Invitation.revoked_at == None,
        or_(Invitation.child_id == None, Invitation.child_id == child.id),
    ).all()
    for invite in invites:
        if invite.email.lower() == owner.user.email.lower():
            continue
        account = db.query(User).filter(func.lower(User.email) == invite.email.lower()).first()
        profile = account.profile if account else None
        mapped = access_level(db, account, child) if account else None
        access = mapped if mapped in ("parent", "guardian", "external") else (
            "parent" if invite.role == RoleType.PARENT else "guardian" if invite.role in (RoleType.GUARDIAN, RoleType.FAMILY, RoleType.CARER) else "external"
        )
        people.append({
            "user_id": account.id if account else None,
            "name": profile.name if profile else None,
            "email": invite.email,
            "role": invite.role.name if invite.role else None,
            "access": access,
            "avatar_url": get_file_url(profile.avatar_url) if profile else None,
        })
    return {"people": people}


@router.get("/{child_id}")
def get_child(
    child_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    child = db.query(Child).filter(Child.id == child_id).first()
    if not child:
        raise HTTPException(status_code=404, detail="Child not found")
    access = require_access(db, current_user, child)
    payload = child_dict(child, access)
    if access == "owner":
        invites = db.query(Invitation).filter(
            Invitation.profile_id == child.profile_id,
            or_(Invitation.child_id == None, Invitation.child_id == child.id),
        ).all()
        payload["invitations"] = [invitation_dict(item) for item in invites]
    return payload


@router.patch("/{child_id}")
async def update_child(
    child_id: int,
    name: str = Form(None),
    gender: str = Form(None),
    birth_date: str = Form(None),
    categories: str = Form(None),
    personalization_questions: str = Form(None),
    avatar_file: UploadFile = File(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    child = db.query(Child).filter(Child.id == child_id).first()
    if not child:
        raise HTTPException(status_code=404, detail="Child not found")
    access = require_editor(db, current_user, child)

    update_data = {}
    if name is not None:
        update_data["name"] = name
    if gender is not None:
        try:
            update_data["gender"] = GenderType(int(gender)) if gender.isdigit() else GenderType[gender]
        except (KeyError, ValueError):
            raise HTTPException(status_code=400, detail="Invalid gender")
    if birth_date is not None:
        try:
            update_data["birth_date"] = datetime.strptime(birth_date, "%Y-%m-%d").date()
        except ValueError:
            raise HTTPException(status_code=400, detail="birth_date must be YYYY-MM-DD")
    if categories is not None:
        try:
            update_data["categories"] = json.loads(categories)
        except json.JSONDecodeError:
            raise HTTPException(status_code=400, detail="Invalid categories JSON format")
    if personalization_questions is not None:
        try:
            update_data["personalization_questions"] = json.loads(personalization_questions)
        except json.JSONDecodeError:
            raise HTTPException(status_code=400, detail="Invalid personalization questions JSON format")

    old_avatar = None
    if avatar_file:
        old_avatar = child.avatar_url
        update_data["avatar_url"] = await save_image(avatar_file)

    if not update_data:
        raise HTTPException(status_code=400, detail="No valid fields to update")

    db.query(Child).filter(Child.id == child.id).update(update_data)
    try:
        db.commit()
        db.refresh(child)
        if old_avatar and avatar_file and old_avatar != "media/images/default.jpeg":
            delete_file(old_avatar)
        return child_dict(child, access)
    except Exception as e:
        db.rollback()
        if avatar_file and "avatar_url" in update_data:
            delete_file(update_data["avatar_url"])
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/{child_id}")
def delete_child(
    child_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    child = db.query(Child).filter(Child.id == child_id).first()
    if not child:
        raise HTTPException(status_code=404, detail="Child not found")
    access = require_access(db, current_user, child)
    if access != "owner":
        raise HTTPException(status_code=403, detail="Only the parent who owns this child can delete them")
    db.delete(child)
    db.commit()
    return {"detail": "Child deleted"}
