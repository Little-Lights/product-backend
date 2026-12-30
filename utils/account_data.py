"""Account deletion (30 day grace) and the family data export.

Deleting follows the database's own foreign keys (read from the models), so a table added
later is cleaned up too: rows that point at a deleted row with ON DELETE CASCADE (or no rule)
are deleted, rows with ON DELETE SET NULL are kept and cleared. This works the same on
Postgres and on the SQLite used by tests. Files (photos, voice notes, videos) are deleted
after the database commit.
"""
import logging
from datetime import date, datetime, timedelta
from enum import Enum
from typing import Any, Dict, Iterable, List, Optional, Set

from sqlalchemy import Table, delete, func, or_, select, update
from sqlalchemy.orm import Session

from db.models import (
    UserConsent,
    Base,
    CareDocument,
    CareJourneyMoment,
    Cheer,
    Child,
    ChildModePin,
    Invitation,
    InviteRequest,
    Note,
    Profile,
    Routine,
    RoutineStep,
    User,
    VerificationOTP,
)
from routers.child import access_level
from utils.file_handler import delete_file, get_file_url
from utils.invites import DEFAULT_AVATAR

logger = logging.getLogger("littlelights")

# One number for "how long can you change your mind". Used by the routes, the email and the job.
GRACE_PERIOD = timedelta(days=30)
GRACE_DAYS = GRACE_PERIOD.days

CHUNK = 400


def now() -> datetime:
    return datetime.now()


def days_left(delete_after: datetime, at: Optional[datetime] = None) -> int:
    seconds = (delete_after - (at or now())).total_seconds()
    return max(0, int(-(-seconds // 86400)))


# ---------- deleting ----------


def _single_pk(table: Table) -> Any:
    columns = list(table.primary_key.columns)
    if len(columns) != 1:
        raise RuntimeError(f"{table.name} has no single-column primary key")
    return columns[0]


def purge_rows(db: Session, table: Table, ids: Iterable[Any], _seen: Optional[Set[str]] = None) -> int:
    """Delete rows of table with these primary keys, and everything that depends on them."""
    wanted = list(dict.fromkeys(ids))
    if not wanted:
        return 0
    removed = 0
    for start in range(0, len(wanted), CHUNK):
        part = wanted[start:start + CHUNK]
        for other in Base.metadata.sorted_tables:
            for fk in other.foreign_keys:
                if fk.column.table is not table or other is table:
                    continue
                column = fk.parent
                if (fk.ondelete or "").upper() == "SET NULL":
                    db.execute(update(other).where(column.in_(part)).values({column.name: None}))
                    continue
                pk = _single_pk(other)
                found = [row[0] for row in db.execute(select(pk).where(column.in_(part)))]
                purge_rows(db, other, found)
        result: Any = db.execute(delete(table).where(_single_pk(table).in_(part)))
        removed += result.rowcount or 0
    return removed


def _paths(rows: Iterable[Any]) -> List[str]:
    return [value for (value,) in rows if value and value != DEFAULT_AVATAR]


def media_for_user(db: Session, user: Any) -> List[str]:
    """Every stored file that goes when this account goes."""
    paths: List[str] = []
    profile: Any = db.query(Profile).filter(Profile.user_id == user.id).first()
    if profile is None:
        return paths
    paths += _paths([(profile.avatar_url,)])
    children: Any = db.query(Child).filter(Child.profile_id == profile.id).all()
    ids = [child.id for child in children]
    paths += _paths((child.avatar_url,) for child in children)
    if ids:
        paths += _paths(db.query(Note.photo_url).filter(Note.child_id.in_(ids)).all())
        paths += _paths(db.query(Cheer.media_url).filter(Cheer.child_id.in_(ids)).all())
        paths += _paths(db.query(CareJourneyMoment.photo_key).filter(CareJourneyMoment.child_id.in_(ids)).all())
        paths += _paths(db.query(CareDocument.file_key).filter(CareDocument.child_id.in_(ids)).all())
        step_rows = db.query(RoutineStep.photo_url).join(Routine, Routine.id == RoutineStep.routine_id)
        paths += _paths(step_rows.filter(Routine.child_id.in_(ids)).all())
    return list(dict.fromkeys(paths))


def delete_account_now(db: Session, user: Any) -> Dict[str, Any]:
    """Permanently delete one account. Owners also lose their family: children and everything about them."""
    user_id, email = user.id, (user.email or "").lower()
    paths = media_for_user(db, user)
    db.query(VerificationOTP).filter(func.lower(VerificationOTP.email) == email).delete(synchronize_session=False)
    db.query(InviteRequest).filter(
        or_(func.lower(InviteRequest.requester_email) == email, func.lower(InviteRequest.parent_email) == email)
    ).delete(synchronize_session=False)
    # Invites sent to this email, pending or accepted: their access to other families ends here.
    db.query(Invitation).filter(func.lower(Invitation.email) == email).delete(synchronize_session=False)
    purge_rows(db, User.__table__, [user_id])  # type: ignore[arg-type]
    db.commit()
    db.expire_all()
    removed_files = 0
    for path in paths:
        try:
            if delete_file(path):
                removed_files += 1
        except Exception:
            logger.warning("could not delete a stored file for a deleted account")
    return {"user_id": user_id, "files_removed": removed_files}


def purge_due(db: Session, at: Optional[datetime] = None) -> Dict[str, int]:
    """Delete every account whose 30 days are over. Safe to run as often as you like."""
    moment = at or now()
    summary = {"due": 0, "deleted": 0, "failed": 0, "files_removed": 0}
    when: Any = User.delete_after
    due: Any = db.query(User).filter(when.isnot(None), when <= moment).all()
    for user in due:
        summary["due"] += 1
        try:
            result = delete_account_now(db, user)
        except Exception:
            db.rollback()
            logger.exception("account deletion failed")
            summary["failed"] += 1
            continue
        summary["deleted"] += 1
        summary["files_removed"] += result["files_removed"]
    return summary


# ---------- family impact (shown before the owner confirms) ----------


def family_impact(db: Session, user: Any) -> Dict[str, Any]:
    profile: Any = user.profile
    if profile is None:
        return {"children": 0, "other_members": []}
    children = db.query(Child).filter(Child.profile_id == profile.id).count()
    email = (user.email or "").lower()
    invites: Any = db.query(Invitation).filter(
        Invitation.profile_id == profile.id, Invitation.is_accepted.is_(True)
    ).all()
    seen: Dict[str, Dict[str, Any]] = {}
    for invite in invites:
        address = (invite.email or "").lower()
        if address and address != email and address not in seen:
            seen[address] = {"email": address, "role": invite.role.name if invite.role else None, "label": invite.label}
    return {"children": children, "other_members": list(seen.values())}


# ---------- export ----------

SECRET_COLUMNS = {"password", "pin_hash", "code", "otp", "code_hash", "token", "token_hash", "token_encrypted"}
FILE_COLUMNS = {"avatar_url", "photo_url", "media_url"}


def _value(name: str, value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Enum):
        return value.name
    if name in FILE_COLUMNS and isinstance(value, str):
        return get_file_url(value)
    return value


def row_dict(row: Any, drop: Iterable[str] = ()) -> Dict[str, Any]:
    skip = SECRET_COLUMNS | set(drop)
    table: Table = row.__table__
    return {column.name: _value(column.name, getattr(row, column.key)) for column in table.columns if column.name not in skip}


# Tables whose rows belong to one child (child_id), exported under the child.
CHILD_TABLES = (
    "notes", "routines", "day_items", "occurrences", "coin_prefs", "coin_requests", "coin_ledger",
    "child_items", "rewards", "treat_requests", "cheers", "schedule_skill_children", "game_attempts",
    "care_lighthouses", "care_allergies", "care_emergency_steps", "care_emergency_contacts",
    "care_safe_foods", "care_mealtime_tips", "care_meal_check_ins", "care_medicines", "care_dose_logs",
    "care_calm_plans", "care_journey_moments", "care_documents", "care_notes",
    "care_observations", "care_share_links",
    "care_conditions", "care_seizure_plans", "care_access_events",
    "child_game_progress", "play_sessions", "answer_events",
)


def _models_by_table() -> Dict[str, Any]:
    return {mapper.class_.__tablename__: mapper.class_ for mapper in Base.registry.mappers}


def export_family(db: Session, user: Any, profile: Any) -> Dict[str, Any]:
    """Everything about one family the caller is allowed to manage, as plain JSON.
    Passwords, PIN hashes, invite codes and push tokens are never included. Files are
    listed as links (the app can download them); they are not inlined."""
    models = _models_by_table()
    kids: Any = db.query(Child).filter(Child.profile_id == profile.id).order_by(Child.id).all()
    kids = [child for child in kids if access_level(db, user, child) in ("owner", "parent")]
    children = []
    for child in kids:
        entry: Dict[str, Any] = row_dict(child)
        entry["age"] = child.age
        for name in CHILD_TABLES:
            model = models[name]
            rows: Any = db.query(model).filter(model.child_id == child.id).order_by(*list(model.__table__.primary_key.columns)).all()
            drop = ("token_hash", "token_encrypted") if name == "care_share_links" else ()
            items = [row_dict(row, drop=drop) for row in rows]
            if name == "routines":
                for item, row in zip(items, rows, strict=True):
                    item["steps"] = [row_dict(step) for step in row.steps]
            entry[name] = items
        children.append(entry)
    child_ids = {child.id for child in kids}
    members: Any = db.query(Invitation).filter(Invitation.profile_id == profile.id).order_by(Invitation.id).all()
    member_rows = []
    for invite in members:
        if invite.child_id is not None and invite.child_id not in child_ids:
            continue
        who: Any = db.query(User).filter(func.lower(User.email) == (invite.email or "").lower()).first()
        entry = row_dict(invite, drop=("profile_id",))
        entry["name"] = who.profile.name if who is not None and who.profile is not None else None
        member_rows.append(entry)
    has_pin = db.query(ChildModePin.id).filter(ChildModePin.profile_id == profile.id).first() is not None
    owner: Any = db.query(User).filter(User.id == profile.user_id).first()
    consent_row: Any = db.query(UserConsent).filter(UserConsent.user_id == user.id).first()
    return {
        "format": "little-lights-export",
        "version": 1,
        "exported_at": now().isoformat(),
        "family": {
            "profile_id": profile.id,
            "owner_name": profile.name,
            "owner_email": owner.email if owner is not None else None,
            "child_mode_pin_set": has_pin,
        },
        "account": {
            "user_id": user.id,
            "email": user.email,
            "name": user.profile.name if user.profile is not None else None,
            "created_at": _value("created_at", user.created_at),
            "email_verified": bool(user.is_verified),
            "consent": row_dict(consent_row, drop=("id", "user_id")) if consent_row is not None else None,
        },
        "children": children,
        "members": member_rows,
        "note": "Photos, voice notes and videos are listed as links. Passwords, PIN hashes and invite codes are not included.",
    }
