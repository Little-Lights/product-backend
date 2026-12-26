"""Care notes for the Care tab. Separate from Add-sheet notes in routers/notes.py.

Parents see every care note and can change them. Therapists see only notes
marked parents_therapist, and cannot change them. Carers cannot open Care notes.
"""
from typing import Any, Dict, Optional, Tuple, Union

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from sqlalchemy import or_
from sqlalchemy.orm import Session

from db.models import CareNote, User, _now, get_db
from routers.child import require_verified
from schemas.care_notes import CareNoteCreate, CareNoteUpdate
from utils.auth import get_current_user
from utils.care_access import can_edit_care, require_care_child, require_care_editor
from utils.errors import error_response
from utils.notify import notify_circle, safe_notify

router = APIRouter(prefix="/api/care/children/{child_id}/notes")

TAGS = ("School", "Therapy", "Home", "Food")


def _iso(value: Any) -> Optional[str]:
    return value.isoformat() if value else None


def _author_name(user: Any) -> str:
    profile = user.profile
    if profile is not None and profile.name:
        return profile.name
    return user.email or ""


def note_dict(row: Any) -> Dict[str, Any]:
    return {
        "id": row.id,
        "child_id": row.child_id,
        "title": row.title,
        "body": row.body or "",
        "tag": row.tag,
        "visibility": row.visibility,
        "author_id": row.author_id,
        "author_name": row.author_name or "",
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
    }


def _care_notes_access(db: Session, user: Any, child_id: int) -> Union[Tuple[Any, str], JSONResponse]:
    loaded = require_care_child(db, user, child_id, permission="notes")
    if not isinstance(loaded, tuple):
        return loaded
    child, role = loaded
    if role == "carer":
        return error_response(status.HTTP_403_FORBIDDEN, "Care notes are for parents and therapists", "forbidden")
    return child, role


def _editor(db: Session, user: Any, child_id: int) -> Union[Tuple[Any, str], JSONResponse]:
    loaded = _care_notes_access(db, user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, role = loaded
    denied = require_care_editor(role)
    if denied:
        return denied
    return child, role


def _save_failed(db: Session) -> JSONResponse:
    db.rollback()
    return error_response(status.HTTP_400_BAD_REQUEST, "Could not save that. Please try again.", "save_failed")


def _visible(row: Any, role: str) -> bool:
    if can_edit_care(role):
        return True
    return role == "therapist" and row.visibility == "parents_therapist"


@router.get("", response_model=None)
def list_care_notes(
    child_id: int,
    q: Optional[str] = None,
    tag: Optional[str] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    loaded = _care_notes_access(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, role = loaded
    if tag is not None and tag not in TAGS:
        return error_response(status.HTTP_400_BAD_REQUEST, "Unknown note tag", "bad_tag")
    query = db.query(CareNote).filter(CareNote.child_id == child.id)
    if role == "therapist":
        query = query.filter(CareNote.visibility == "parents_therapist")
    if tag:
        query = query.filter(CareNote.tag == tag)
    needle = (q or "").strip()
    if needle:
        like = f"%{needle}%"
        query = query.filter(or_(CareNote.title.ilike(like), CareNote.body.ilike(like)))
    rows: Any = query.order_by(CareNote.created_at.desc(), CareNote.id.desc()).all()
    return {
        "child_id": child.id,
        "notes": [note_dict(row) for row in rows if _visible(row, role)],
        "permissions": {"can_edit": can_edit_care(role)},
    }


@router.post("", status_code=status.HTTP_201_CREATED, response_model=None)
def create_care_note(
    child_id: int,
    data: CareNoteCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    loaded = _editor(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, _role = loaded
    user: Any = current_user
    row = CareNote(
        child_id=child.id,
        title=data.title.strip(),
        body=(data.body or "").strip(),
        tag=data.tag,
        visibility=data.visibility,
        author_id=user.id,
        author_name=_author_name(user),
    )
    db.add(row)
    try:
        db.commit()
    except Exception:
        return _save_failed(db)
    db.refresh(row)
    safe_notify(
        notify_circle,
        db,
        child,
        skip_id=user.id,
        category="care",
        kind="care_note",
        title="New care note",
        body=row.title,
        href="/(tabs)/care/notes",
        actor_id=user.id,
        data={"note_id": row.id},
    )
    return JSONResponse(note_dict(row), status_code=status.HTTP_201_CREATED)


@router.patch("/{note_id}", response_model=None)
def update_care_note(
    child_id: int,
    note_id: int,
    data: CareNoteUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    loaded = _editor(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, _role = loaded
    row: Any = db.query(CareNote).filter(CareNote.id == note_id, CareNote.child_id == child.id).first()
    if row is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Note not found", "note_not_found")
    changes = data.model_dump(exclude_unset=True)
    if not changes:
        return error_response(status.HTTP_400_BAD_REQUEST, "Nothing to change", "nothing_to_change")
    if "title" in changes and (changes["title"] is None or not str(changes["title"]).strip()):
        return error_response(status.HTTP_400_BAD_REQUEST, "A note needs a title.", "title_required")
    for field, value in changes.items():
        setattr(row, field, value.strip() if isinstance(value, str) else value)
    row.updated_at = _now()
    try:
        db.commit()
    except Exception:
        return _save_failed(db)
    db.refresh(row)
    return note_dict(row)


@router.delete("/{note_id}", response_model=None)
def delete_care_note(
    child_id: int,
    note_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    loaded = _editor(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, _role = loaded
    row: Any = db.query(CareNote).filter(CareNote.id == note_id, CareNote.child_id == child.id).first()
    if row is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Note not found", "note_not_found")
    db.delete(row)
    try:
        db.commit()
    except Exception:
        return _save_failed(db)
    return {"detail": "Note deleted", "id": note_id}

