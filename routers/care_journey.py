"""Journey moments: milestones and notes on the child's story, with an optional photo."""
import re
from datetime import datetime
from typing import Any, Dict, Optional, Tuple, Union

from fastapi import APIRouter, Depends, File, UploadFile, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from db.models import CareJourneyMoment, User, _now, get_db
from routers.child import require_verified
from schemas.care_journey import JourneyCreate, JourneyUpdate
from utils.auth import get_current_user
from utils.care_access import can_edit_care, require_care_child, require_care_editor
from utils.errors import error_response
from utils.file_handler import delete_file, get_file_url
from utils.image_upload import PhotoError, store_photo

router = APIRouter(prefix="/api/care/children/{child_id}/journey")

DATE_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _iso(value: Any) -> Optional[str]:
    return value.isoformat() if value else None


def _author_name(user: Any) -> str:
    profile = user.profile
    if profile is not None and profile.name:
        return profile.name
    return user.email or ""


def _valid_date_iso(value: Optional[str]) -> bool:
    if not value or not DATE_ISO.fullmatch(value):
        return False
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        return False
    return True


def moment_dict(row: Any) -> Dict[str, Any]:
    return {
        "id": row.id,
        "child_id": row.child_id,
        "title": row.title,
        "body": row.body or "",
        "tag": row.tag,
        "date_iso": row.date_iso,
        "author_id": row.author_id,
        "author_name": row.author_name or "",
        "photo_url": get_file_url(row.photo_key) if row.photo_key else None,
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
    }


def _load_care(db: Session, user: Any, child_id: int) -> Union[Tuple[Any, str], JSONResponse]:
    return require_care_child(db, user, child_id, permission="wins")


def _editor(db: Session, user: Any, child_id: int) -> Union[Tuple[Any, str], JSONResponse]:
    loaded = _load_care(db, user, child_id)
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


def _moment(db: Session, child_id: int, moment_id: int) -> Any:
    return db.query(CareJourneyMoment).filter(
        CareJourneyMoment.id == moment_id, CareJourneyMoment.child_id == child_id
    ).first()


@router.get("", response_model=None)
def list_journey(
    child_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    loaded = _load_care(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, role = loaded
    rows: Any = (
        db.query(CareJourneyMoment)
        .filter(CareJourneyMoment.child_id == child.id)
        .order_by(CareJourneyMoment.date_iso.desc(), CareJourneyMoment.created_at.desc(), CareJourneyMoment.id.desc())
        .all()
    )
    return {
        "child_id": child.id,
        "moments": [moment_dict(row) for row in rows],
        "permissions": {"can_edit": can_edit_care(role)},
    }


@router.post("", status_code=status.HTTP_201_CREATED, response_model=None)
def create_moment(
    child_id: int,
    data: JourneyCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    loaded = _editor(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, _role = loaded
    if not _valid_date_iso(data.date_iso):
        return error_response(status.HTTP_400_BAD_REQUEST, "date_iso must be YYYY-MM-DD", "bad_date")
    user: Any = current_user
    row = CareJourneyMoment(
        child_id=child.id,
        title=data.title.strip(),
        body=(data.body or "").strip(),
        tag=data.tag,
        date_iso=data.date_iso,
        author_id=user.id,
        author_name=_author_name(user),
    )
    db.add(row)
    try:
        db.commit()
    except Exception:
        return _save_failed(db)
    db.refresh(row)
    return JSONResponse(moment_dict(row), status_code=status.HTTP_201_CREATED)


@router.patch("/{moment_id}", response_model=None)
def update_moment(
    child_id: int,
    moment_id: int,
    data: JourneyUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    loaded = _editor(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, _role = loaded
    row = _moment(db, child.id, moment_id)
    if row is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Moment not found", "moment_not_found")
    changes = data.model_dump(exclude_unset=True)
    if not changes:
        return error_response(status.HTTP_400_BAD_REQUEST, "Nothing to change", "nothing_to_change")
    if "date_iso" in changes and not _valid_date_iso(changes["date_iso"]):
        return error_response(status.HTTP_400_BAD_REQUEST, "date_iso must be YYYY-MM-DD", "bad_date")
    if "title" in changes and changes["title"] is None:
        return error_response(status.HTTP_400_BAD_REQUEST, "A moment needs a title.", "title_required")
    for field, value in changes.items():
        setattr(row, field, value.strip() if isinstance(value, str) else value)
    row.updated_at = _now()
    try:
        db.commit()
    except Exception:
        return _save_failed(db)
    db.refresh(row)
    return moment_dict(row)


@router.delete("/{moment_id}", response_model=None)
def delete_moment(
    child_id: int,
    moment_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    loaded = _editor(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, _role = loaded
    row = _moment(db, child.id, moment_id)
    if row is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Moment not found", "moment_not_found")
    photo = row.photo_key
    db.delete(row)
    try:
        db.commit()
    except Exception:
        return _save_failed(db)
    if photo:
        delete_file(photo)
    return {"detail": "Moment deleted", "id": moment_id}


@router.post("/{moment_id}/photo", response_model=None)
async def upload_moment_photo(
    child_id: int,
    moment_id: int,
    photo_file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Optional photo on a journey moment (JPEG, PNG or WebP, up to 8 MB; EXIF removed)."""
    require_verified(current_user)
    loaded = _editor(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, _role = loaded
    row = _moment(db, child.id, moment_id)
    if row is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Moment not found", "moment_not_found")
    try:
        stored = await store_photo(photo_file)
    except PhotoError as exc:
        return error_response(exc.status_code, exc.detail, exc.code)
    old = row.photo_key
    row.photo_key = stored
    row.updated_at = _now()
    try:
        db.commit()
    except Exception:
        delete_file(stored)
        return _save_failed(db)
    db.refresh(row)
    if old:
        delete_file(old)
    return moment_dict(row)


@router.delete("/{moment_id}/photo", response_model=None)
def remove_moment_photo(
    child_id: int,
    moment_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    loaded = _editor(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, _role = loaded
    row = _moment(db, child.id, moment_id)
    if row is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Moment not found", "moment_not_found")
    old = row.photo_key
    row.photo_key = None
    row.updated_at = _now()
    try:
        db.commit()
    except Exception:
        return _save_failed(db)
    db.refresh(row)
    if old:
        delete_file(old)
    return moment_dict(row)

