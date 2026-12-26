"""Create in-app notifications, send Expo push, and email the same update.

A failure here must never undo the action that triggered it. Callers wrap
notify_* in try/except, and these helpers also swallow send errors.
"""
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from db.models import Child, Invitation, Notification, NotificationPrefs, Profile, PushToken, User
from utils import push_notification
from utils.care_events import utc_z
from utils.email_sender import send_notification_email


def utc_stamp(value):
    return utc_z(value)

CATEGORIES = ("guardian", "learning", "calendar", "care", "safety", "activity")
PREF_FIELDS = ("push_enabled", "in_app_enabled", "email_enabled", *CATEGORIES)
# These kinds already send a dedicated invite or join-request email.
EMAIL_ALREADY_SENT = {"invite_received", "invite_request"}
CATEGORY_LABELS = {
    "guardian": "Family",
    "learning": "Learning",
    "calendar": "Calendar",
    "care": "Care",
    "safety": "Safety",
    "activity": "Today",
}


def prefs_for(db: Session, user_id: int) -> Any:
    row: Any = db.query(NotificationPrefs).filter(NotificationPrefs.user_id == user_id).first()
    if row is not None:
        return row
    row = NotificationPrefs(user_id=user_id, updated_at=datetime.now())
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def prefs_dict(row: Any) -> Dict[str, Any]:
    values = {field: bool(getattr(row, field, True)) for field in PREF_FIELDS}
    return values


def notification_dict(row: Any) -> Dict[str, Any]:
    return {
        "id": row.id,
        "child_id": row.child_id,
        "category": row.category,
        "kind": row.kind,
        "title": row.title,
        "body": row.body or "",
        "href": row.href,
        "data": row.data or {},
        "read": row.read_at is not None,
        "created_at": utc_stamp(row.created_at),
    }


def user_by_email(db: Session, email: Optional[str]) -> Optional[Any]:
    value = (email or "").strip().lower()
    if not value:
        return None
    return db.query(User).filter(func.lower(User.email) == value, User.is_active == True).first()  # noqa: E712


def owner_user(db: Session, profile_id: int) -> Optional[Any]:
    profile: Any = db.query(Profile).filter(Profile.id == profile_id).first()
    if profile is None:
        return None
    return db.query(User).filter(User.id == profile.user_id, User.is_active == True).first()  # noqa: E712


def announce_invite_accepted(db: Session, invitation: Any, user: Any, profile: Any) -> None:
    """Tell the owner who joined. Wait for a real name when signup has not saved one yet."""
    owner = owner_user(db, invitation.profile_id)
    if owner is None:
        return
    who = ((getattr(profile, "name", None) or "").strip() if profile is not None else "")
    existing: Any = (
        db.query(Notification)
        .filter(
            Notification.user_id == owner.id,
            Notification.kind == "invite_accepted",
            Notification.actor_id == user.id,
        )
        .order_by(Notification.id.desc())
        .first()
    )
    if existing is not None:
        if who:
            next_body = f"{who} joined your family."
            if existing.body != next_body:
                existing.body = next_body
                db.commit()
        return
    if not who:
        return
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
        actor_id=user.id,
        data={"invitation_id": invitation.id},
    )


def circle_users(db: Session, child: Any, skip_id: Optional[int] = None) -> List[Any]:
    """Grown-ups who can still see this child."""
    found: Dict[int, Any] = {}
    owner = owner_user(db, child.profile_id)
    if owner is not None:
        found[owner.id] = owner
    invites: Any = db.query(Invitation).filter(
        Invitation.profile_id == child.profile_id,
        Invitation.is_accepted == True,  # noqa: E712
        Invitation.revoked_at == None,  # noqa: E711
    ).all()
    emails = {
        (invite.email or "").strip().lower()
        for invite in invites
        if invite.child_id in (None, child.id) and invite.email
    }
    if emails:
        from routers.child import access_level

        users: Any = db.query(User).filter(func.lower(User.email).in_(list(emails)), User.is_active == True).all()  # noqa: E712
        for user in users:
            if access_level(db, user, child):
                found[user.id] = user
    if skip_id:
        found.pop(skip_id, None)
    return list(found.values())


def _allowed(prefs: Any, category: str) -> bool:
    if category not in CATEGORIES:
        return True
    return bool(getattr(prefs, category, True))


def _push(db: Session, user_id: int, title: str, body: str, data: Dict[str, Any]) -> None:
    tokens: Any = db.query(PushToken).filter(
        PushToken.user_id == user_id, PushToken.disabled_at == None  # noqa: E711
    ).all()
    if not tokens:
        return
    messages = [
        {
            "to": token.token,
            "title": title,
            "body": body,
            "sound": "default",
            "data": data,
            "channelId": "safety" if data.get("category") == "safety" else "reminders",
        }
        for token in tokens
    ]
    try:
        tickets = push_notification.send_expo_push(messages)
    except Exception:
        return
    dirty = False
    for token, ticket in zip(tokens, tickets, strict=False):
        if (ticket.get("details") or {}).get("error") == "DeviceNotRegistered":
            token.disabled_at = datetime.now()
            dirty = True
    if dirty:
        db.commit()


def notify_user(
    db: Session,
    user_id: int,
    *,
    category: str,
    kind: str,
    title: str,
    body: str,
    href: Optional[str] = None,
    child_id: Optional[int] = None,
    actor_id: Optional[int] = None,
    data: Optional[Dict[str, Any]] = None,
) -> None:
    if actor_id and actor_id == user_id:
        return
    user: Any = db.query(User).filter(User.id == user_id, User.is_active == True).first()  # noqa: E712
    if user is None:
        return
    prefs = prefs_for(db, user_id)
    if not _allowed(prefs, category):
        return
    payload = {"category": category, "kind": kind, **(data or {})}
    if child_id:
        payload["child_id"] = child_id
    if href:
        payload["href"] = href
    row_id = None
    if prefs.in_app_enabled:
        row = Notification(
            user_id=user_id,
            child_id=child_id,
            actor_id=actor_id,
            category=category,
            kind=kind,
            title=title[:120],
            body=(body or "")[:300],
            href=href,
            data=payload,
            created_at=datetime.now(),
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        row_id = row.id
        payload["notification_id"] = row_id
    if prefs.push_enabled:
        _push(db, user_id, title[:120], (body or "")[:300], payload)
    if bool(getattr(prefs, "email_enabled", True)) and kind not in EMAIL_ALREADY_SENT:
        _email(user, category, title[:120], (body or "")[:300])


def _email(user: Any, category: str, title: str, body: str) -> None:
    address = (getattr(user, "email", None) or "").strip()
    if not address:
        return
    try:
        send_notification_email(
            address,
            title,
            body,
            CATEGORY_LABELS.get(category, "Update"),
        )
    except Exception:
        return


def notify_users(db: Session, users: Iterable[Any], **kwargs: Any) -> None:
    for user in users:
        notify_user(db, user.id, **kwargs)


def notify_circle(db: Session, child: Any, *, skip_id: Optional[int] = None, **kwargs: Any) -> None:
    notify_users(db, circle_users(db, child, skip_id=skip_id), child_id=child.id, **kwargs)


def safe_notify(fn, *args: Any, **kwargs: Any) -> None:
    try:
        fn(*args, **kwargs)
    except Exception:
        db = args[0] if args else kwargs.get("db")
        if db is not None:
            try:
                db.rollback()
            except Exception:
                pass
