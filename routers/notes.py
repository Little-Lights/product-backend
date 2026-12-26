"""Notes and little wins (Add sheet: Note, Little win; screens 09, 10, 15, 16, s048).

Anyone in the family who can see the child can write one. Parents see every
note; other grown-ups see notes marked visible_to_family and their own.
Child mode never reaches these routes (utils/child_mode_guard.py).
No coins, streaks or scores here.
"""
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, File, UploadFile, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from db.models import Child, DayItem, Note, Skill, User, get_db
from routers.child import access_level, require_verified
from schemas.notes import NoteCreate, NoteUpdate
from utils.auth import get_current_user
from utils.errors import error_response
from utils.member_permissions import member_has_permission, require_member_permission
from utils.file_handler import delete_file, get_file_url
from utils.image_upload import PhotoError, store_photo

router = APIRouter(prefix="/api/notes")

MANAGERS = ("owner", "parent")


def _iso(value: Any) -> Optional[str]:
    return value.isoformat() if value else None


def note_dict(db: Session, note: Any) -> Dict[str, Any]:
    author: Any = db.query(User).filter(User.id == note.author_id).first() if note.author_id else None
    profile = author.profile if author else None
    skill: Any = db.query(Skill).filter(Skill.id == note.skill_id).first() if note.skill_id else None
    return {
        "id": note.id,
        "child_id": note.child_id,
        "kind": note.kind,
        "body": note.body,
        "tag": note.tag,
        "skill_id": note.skill_id,
        "skill_title": skill.title if skill else None,
        "day_item_id": note.day_item_id,
        "happened_on": _iso(note.happened_on),
        "photo_url": get_file_url(note.photo_url) if note.photo_url else None,
        "visible_to_family": note.visible_to_family,
        "author": {
            "user_id": author.id if author else None,
            "name": profile.name if profile else None,
            "avatar_url": get_file_url(profile.avatar_url) if profile and profile.avatar_url else None,
            "avatar_art_id": profile.avatar_art_id if profile else None,
        },
        "created_at": _iso(note.created_at),
        "updated_at": _iso(note.updated_at),
    }


def _child_access(db: Session, user: Any, child_id: int) -> tuple:
    child: Any = db.query(Child).filter(Child.id == child_id).first()
    access = access_level(db, user, child) if child is not None else None
    return child, access


def _perm_for_kind(kind: Optional[str]) -> str:
    return "wins" if (kind or "").lower() == "win" else "notes"


def _can_see(note: Any, user: Any, access: Optional[str]) -> bool:
    return access is not None and (access in MANAGERS or note.visible_to_family or note.author_id == user.id)


def _can_change(note: Any, user: Any, access: Optional[str]) -> bool:
    return access is not None and (access in MANAGERS or note.author_id == user.id)


def _check_links(db: Session, child_id: int, skill_id: Optional[int], day_item_id: Optional[int]) -> Optional[JSONResponse]:
    if skill_id is not None and db.query(Skill.id).filter(Skill.id == skill_id).first() is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Lesson not found", "skill_not_found")
    if day_item_id is not None:
        item: Any = db.query(DayItem).filter(DayItem.id == day_item_id).first()
        if item is None or item.child_id != child_id:
            return error_response(status.HTTP_404_NOT_FOUND, "Day item not found", "day_item_not_found")
    return None


def _load(db: Session, user: Any, note_id: int, change: bool = False) -> Any:
    note: Any = db.query(Note).filter(Note.id == note_id).first()
    if note is None:
        return None
    child, access = _child_access(db, user, note.child_id)
    if child is None or not member_has_permission(db, user, child, _perm_for_kind(note.kind)):
        return None
    allowed = _can_change(note, user, access) if change else _can_see(note, user, access)
    if not allowed:
        # Seeing it but not owning it is 403; not seeing it at all is 404.
        if change and _can_see(note, user, access):
            return "forbidden"
        return None
    return note


def _found(result: Any) -> Optional[JSONResponse]:
    if result is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Note not found", "note_not_found")
    if result == "forbidden":
        return error_response(status.HTTP_403_FORBIDDEN, "Only the writer or a parent can change this.", "not_your_note")
    return None


@router.post("", status_code=status.HTTP_201_CREATED, response_model=None)
def create_note(
    data: NoteCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Save a note or a little win. Returns the whole note so the app can open it."""
    require_verified(current_user)
    user: Any = current_user
    child, access = _child_access(db, user, data.child_id)
    if child is None or access is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Child not found", "child_not_found")
    denied = require_member_permission(db, user, child, _perm_for_kind(data.kind))
    if denied is not None:
        return denied
    problem = _check_links(db, child.id, data.skill_id, data.day_item_id)
    if problem:
        return problem
    note = Note(author_id=user.id, **data.model_dump())
    note.body = note.body.strip()
    db.add(note)
    db.commit()
    db.refresh(note)
    return JSONResponse(note_dict(db, note), status_code=status.HTTP_201_CREATED)


@router.get("/children/{child_id}", response_model=None)
def list_notes(
    child_id: int,
    kind: Optional[str] = None,
    skill_id: Optional[int] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Notes and wins for a child, newest first. Filter by kind (note or win) or lesson."""
    require_verified(current_user)
    user: Any = current_user
    child, access = _child_access(db, user, child_id)
    if child is None or access is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Child not found", "child_not_found")
    if kind is not None and kind not in ("note", "win"):
        return error_response(status.HTTP_400_BAD_REQUEST, "kind must be note or win", "bad_kind")
    query = db.query(Note).filter(Note.child_id == child.id)
    if kind:
        denied = require_member_permission(db, user, child, _perm_for_kind(kind))
        if denied is not None:
            return denied
        query = query.filter(Note.kind == kind)
    else:
        can_notes = member_has_permission(db, user, child, "notes")
        can_wins = member_has_permission(db, user, child, "wins")
        if not can_notes and not can_wins:
            return error_response(status.HTTP_403_FORBIDDEN, "You do not have access to this section for this child.", "permission_denied")
        if not can_notes:
            query = query.filter(Note.kind == "win")
        elif not can_wins:
            query = query.filter(Note.kind == "note")
    if skill_id is not None:
        query = query.filter(Note.skill_id == skill_id)
    notes: Any = query.order_by(Note.created_at.desc(), Note.id.desc()).all()
    return {"child_id": child.id, "notes": [note_dict(db, note) for note in notes if _can_see(note, user, access)]}


@router.get("/{note_id}", response_model=None)
def get_note(note_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_verified(current_user)
    note = _load(db, current_user, note_id)
    problem = _found(note)
    return problem or note_dict(db, note)


@router.patch("/{note_id}", response_model=None)
def update_note(
    note_id: int,
    data: NoteUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    note = _load(db, current_user, note_id, change=True)
    problem = _found(note)
    if problem:
        return problem
    changes = data.model_dump(exclude_unset=True)
    if not changes:
        return error_response(status.HTTP_400_BAD_REQUEST, "Nothing to change", "nothing_to_change")
    if "body" in changes and changes["body"] is None:
        return error_response(status.HTTP_400_BAD_REQUEST, "A note needs some words.", "body_required")
    problem = _check_links(db, note.child_id, changes.get("skill_id"), changes.get("day_item_id"))
    if problem:
        return problem
    for field, value in changes.items():
        setattr(note, field, value.strip() if isinstance(value, str) else value)
    db.commit()
    db.refresh(note)
    return note_dict(db, note)


@router.delete("/{note_id}", response_model=None)
def delete_note(note_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_verified(current_user)
    note = _load(db, current_user, note_id, change=True)
    problem = _found(note)
    if problem:
        return problem
    photo = note.photo_url
    db.delete(note)
    db.commit()
    if photo:
        delete_file(photo)
    return {"detail": "Note deleted", "id": note_id}


@router.post("/{note_id}/photo", response_model=None)
async def upload_note_photo(
    note_id: int,
    photo_file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Optional photo on a note or little win (JPEG, PNG or WebP, up to 8 MB; EXIF removed)."""
    require_verified(current_user)
    note = _load(db, current_user, note_id, change=True)
    problem = _found(note)
    if problem:
        return problem
    try:
        stored = await store_photo(photo_file)
    except PhotoError as exc:
        return error_response(exc.status_code, exc.detail, exc.code)
    old = note.photo_url
    note.photo_url = stored
    db.commit()
    db.refresh(note)
    if old:
        delete_file(old)
    return note_dict(db, note)


@router.delete("/{note_id}/photo", response_model=None)
def remove_note_photo(note_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_verified(current_user)
    note = _load(db, current_user, note_id, change=True)
    problem = _found(note)
    if problem:
        return problem
    old = note.photo_url
    note.photo_url = None
    db.commit()
    db.refresh(note)
    if old:
        delete_file(old)
    return note_dict(db, note)
