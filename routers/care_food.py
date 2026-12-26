"""Food and meals: safe foods, mealtime tips, daily check-ins, and food allergies.

Food allergies are read from care_allergies. Anyone with a Care role can view.
Parents edit the lists. Parents and carers can log a daily check-in.
"""
import re
from datetime import datetime
from typing import Any, Dict, Optional, Tuple, Union

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

from db.models import CareAllergy, CareMealCheckIn, CareMealtimeTip, CareSafeFood, User, _now, get_db
from routers.care_lighthouse import allergy_dict
from routers.child import require_verified
from schemas.care_food import MealCheckInPut, MealtimeTipCreate, MealtimeTipUpdate, SafeFoodCreate, SafeFoodUpdate
from utils.auth import get_current_user
from utils.care_access import can_edit_care, can_log_medicines, require_care_child, require_care_editor
from utils.errors import error_response

router = APIRouter(prefix="/api/care/children/{child_id}/food")

DATE_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _iso(value: Any) -> Optional[str]:
    return value.isoformat() if value else None


def _logger_name(user: Any) -> str:
    profile = user.profile
    if profile is not None and profile.name:
        return profile.name
    return user.email or ""


def safe_food_dict(row: Any) -> Dict[str, Any]:
    return {
        "id": row.id,
        "child_id": row.child_id,
        "name": row.name,
        "note": row.note,
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
    }


def tip_dict(row: Any) -> Dict[str, Any]:
    return {
        "id": row.id,
        "child_id": row.child_id,
        "text": row.text,
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
    }


def check_in_dict(row: Any) -> Dict[str, Any]:
    return {
        "id": row.id,
        "child_id": row.child_id,
        "date_iso": row.date_iso,
        "feeling": row.feeling,
        "logged_by_id": row.logged_by_id,
        "logged_by_name": row.logged_by_name or "",
        "saved_at": _iso(row.saved_at),
    }


def food_payload(db: Session, child_id: int, role: str) -> Dict[str, Any]:
    foods: Any = db.query(CareSafeFood).filter(CareSafeFood.child_id == child_id).order_by(CareSafeFood.id).all()
    tips: Any = db.query(CareMealtimeTip).filter(CareMealtimeTip.child_id == child_id).order_by(CareMealtimeTip.id).all()
    check_ins: Any = (
        db.query(CareMealCheckIn)
        .filter(CareMealCheckIn.child_id == child_id)
        .order_by(CareMealCheckIn.date_iso.desc(), CareMealCheckIn.id.desc())
        .all()
    )
    allergies: Any = (
        db.query(CareAllergy)
        .filter(CareAllergy.child_id == child_id, CareAllergy.is_food_allergy == True)  # noqa: E712
        .order_by(CareAllergy.id)
        .all()
    )
    return {
        "child_id": child_id,
        "safe_foods": [safe_food_dict(row) for row in foods],
        "mealtime_tips": [tip_dict(row) for row in tips],
        "check_ins": [check_in_dict(row) for row in check_ins],
        "food_allergies": [allergy_dict(row) for row in allergies],
        "permissions": {
            "can_edit": can_edit_care(role),
            "can_log_check_in": can_log_medicines(role),
        },
    }


def _load_care(db: Session, user: Any, child_id: int) -> Union[Tuple[Any, str], JSONResponse]:
    return require_care_child(db, user, child_id, permission="passport")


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


def _duplicate_food(db: Session, child_id: int, name: str, except_id: Optional[int] = None) -> Any:
    query = db.query(CareSafeFood).filter(
        CareSafeFood.child_id == child_id,
        func.lower(CareSafeFood.name) == name.lower(),
    )
    if except_id is not None:
        query = query.filter(CareSafeFood.id != except_id)
    return query.first()


def _valid_date_iso(value: str) -> bool:
    if not DATE_ISO.fullmatch(value or ""):
        return False
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        return False
    return True


@router.get("", response_model=None)
def get_food(
    child_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Safe foods, mealtime tips, check-ins and food allergies for this child."""
    require_verified(current_user)
    loaded = _load_care(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, role = loaded
    return food_payload(db, child.id, role)


@router.post("/safe-foods", status_code=status.HTTP_201_CREATED, response_model=None)
def create_safe_food(
    child_id: int,
    data: SafeFoodCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    loaded = _editor(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, _role = loaded
    name = data.name.strip()
    if not name:
        return error_response(status.HTTP_400_BAD_REQUEST, "A safe food needs a name.", "name_required")
    existing = _duplicate_food(db, child.id, name)
    if existing is not None:
        return error_response(
            status.HTTP_409_CONFLICT,
            "That safe food is already on the list.",
            "duplicate_safe_food",
            existing=safe_food_dict(existing),
        )
    note = data.note.strip() if isinstance(data.note, str) else data.note
    row = CareSafeFood(child_id=child.id, name=name, note=note or None)
    db.add(row)
    try:
        db.commit()
    except Exception:
        return _save_failed(db)
    db.refresh(row)
    return JSONResponse(safe_food_dict(row), status_code=status.HTTP_201_CREATED)


@router.patch("/safe-foods/{item_id}", response_model=None)
def update_safe_food(
    child_id: int,
    item_id: int,
    data: SafeFoodUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    loaded = _editor(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, _role = loaded
    row: Any = db.query(CareSafeFood).filter(CareSafeFood.id == item_id, CareSafeFood.child_id == child.id).first()
    if row is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Safe food not found", "safe_food_not_found")
    changes = data.model_dump(exclude_unset=True)
    if not changes:
        return error_response(status.HTTP_400_BAD_REQUEST, "Nothing to change", "nothing_to_change")
    if "name" in changes:
        if changes["name"] is None:
            return error_response(status.HTTP_400_BAD_REQUEST, "A safe food needs a name.", "name_required")
        name = changes["name"].strip()
        if not name:
            return error_response(status.HTTP_400_BAD_REQUEST, "A safe food needs a name.", "name_required")
        existing = _duplicate_food(db, child.id, name, except_id=row.id)
        if existing is not None:
            return error_response(
                status.HTTP_409_CONFLICT,
                "That safe food is already on the list.",
                "duplicate_safe_food",
                existing=safe_food_dict(existing),
            )
        row.name = name
    if "note" in changes:
        note = changes["note"]
        row.note = note.strip() if isinstance(note, str) and note.strip() else None
    row.updated_at = _now()
    try:
        db.commit()
    except Exception:
        return _save_failed(db)
    db.refresh(row)
    return safe_food_dict(row)


@router.delete("/safe-foods/{item_id}", response_model=None)
def delete_safe_food(
    child_id: int,
    item_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    loaded = _editor(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, _role = loaded
    row: Any = db.query(CareSafeFood).filter(CareSafeFood.id == item_id, CareSafeFood.child_id == child.id).first()
    if row is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Safe food not found", "safe_food_not_found")
    db.delete(row)
    try:
        db.commit()
    except Exception:
        return _save_failed(db)
    return {"detail": "Safe food removed", "id": item_id}


@router.post("/tips", status_code=status.HTTP_201_CREATED, response_model=None)
def create_tip(
    child_id: int,
    data: MealtimeTipCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    loaded = _editor(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, _role = loaded
    text = data.text.strip()
    if not text:
        return error_response(status.HTTP_400_BAD_REQUEST, "A mealtime tip needs some words.", "text_required")
    row = CareMealtimeTip(child_id=child.id, text=text)
    db.add(row)
    try:
        db.commit()
    except Exception:
        return _save_failed(db)
    db.refresh(row)
    return JSONResponse(tip_dict(row), status_code=status.HTTP_201_CREATED)


@router.patch("/tips/{tip_id}", response_model=None)
def update_tip(
    child_id: int,
    tip_id: int,
    data: MealtimeTipUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    loaded = _editor(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, _role = loaded
    row: Any = db.query(CareMealtimeTip).filter(
        CareMealtimeTip.id == tip_id, CareMealtimeTip.child_id == child.id
    ).first()
    if row is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Mealtime tip not found", "tip_not_found")
    changes = data.model_dump(exclude_unset=True)
    if not changes:
        return error_response(status.HTTP_400_BAD_REQUEST, "Nothing to change", "nothing_to_change")
    if "text" in changes:
        if changes["text"] is None or not str(changes["text"]).strip():
            return error_response(status.HTTP_400_BAD_REQUEST, "A mealtime tip needs some words.", "text_required")
        row.text = changes["text"].strip()
    row.updated_at = _now()
    try:
        db.commit()
    except Exception:
        return _save_failed(db)
    db.refresh(row)
    return tip_dict(row)


@router.delete("/tips/{tip_id}", response_model=None)
def delete_tip(
    child_id: int,
    tip_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    loaded = _editor(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, _role = loaded
    row: Any = db.query(CareMealtimeTip).filter(
        CareMealtimeTip.id == tip_id, CareMealtimeTip.child_id == child.id
    ).first()
    if row is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Mealtime tip not found", "tip_not_found")
    db.delete(row)
    try:
        db.commit()
    except Exception:
        return _save_failed(db)
    return {"detail": "Mealtime tip removed", "id": tip_id}


@router.put("/check-ins/{date_iso}", response_model=None)
def upsert_check_in(
    child_id: int,
    date_iso: str,
    data: MealCheckInPut,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Save how the meal went on this date. Parents and carers can log this."""
    require_verified(current_user)
    loaded = _load_care(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, role = loaded
    if not can_log_medicines(role):
        return error_response(status.HTTP_403_FORBIDDEN, "Only parents and carers can log this", "forbidden")
    if not _valid_date_iso(date_iso):
        return error_response(status.HTTP_400_BAD_REQUEST, "date_iso must be YYYY-MM-DD", "bad_date")
    user: Any = current_user
    row: Any = db.query(CareMealCheckIn).filter(
        CareMealCheckIn.child_id == child.id, CareMealCheckIn.date_iso == date_iso
    ).first()
    if row is None:
        row = CareMealCheckIn(child_id=child.id, date_iso=date_iso, feeling=data.feeling)
        db.add(row)
    row.feeling = data.feeling
    row.logged_by_id = user.id
    row.logged_by_name = _logger_name(user)
    row.saved_at = _now()
    try:
        db.commit()
    except Exception:
        return _save_failed(db)
    db.refresh(row)
    return check_in_dict(row)
