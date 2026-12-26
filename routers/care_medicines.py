"""Medicines and dose safety.

Parents add and archive medicines. Parents and carers can log a dose.
A second dose within 4 hours, or more than max_in_24h in 24 hours, returns a
warning unless force is true. Archive keeps dose history.
"""
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional, Tuple, Union

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from db.models import CareAllergy, CareDoseLog, CareMedicine, User, _now, get_db
from routers.care_lighthouse import allergy_dict
from routers.child import require_verified
from schemas.care_medicines import DoseLogCreate, MedicineCreate, MedicineUpdate
from utils.auth import get_current_user
from utils.care_access import can_edit_care, can_log_medicines, require_care_child, require_care_editor
from utils.care_events import actor_name, log_care_event
from utils.errors import error_response
from utils.notify import notify_circle, safe_notify

router = APIRouter(prefix="/api/care/children/{child_id}/medicines")

FOUR_HOURS = timedelta(hours=4)
DAY = timedelta(hours=24)


def _iso(value: Any) -> Optional[str]:
    return value.isoformat() if value else None


def _logger_name(user: Any) -> str:
    profile = user.profile
    if profile is not None and profile.name:
        return profile.name
    return user.email or ""


def _naive_logged_at(value: Optional[datetime]) -> datetime:
    if value is None:
        return _now()
    if value.tzinfo is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def medicine_dict(row: Any) -> Dict[str, Any]:
    return {
        "id": row.id,
        "child_id": row.child_id,
        "name": row.name,
        "dose": row.dose,
        "schedule_type": row.schedule_type,
        "scheduled_time": row.scheduled_time,
        "max_in_24h": row.max_in_24h,
        "prescribed_by": row.prescribed_by,
        "notify_parents": bool(row.notify_parents),
        "show_on_lighthouse": bool(row.show_on_lighthouse),
        "archived": bool(row.archived),
        "icon_key": row.icon_key,
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
    }


def dose_log_dict(row: Any) -> Dict[str, Any]:
    return {
        "id": row.id,
        "child_id": row.child_id,
        "medicine_id": row.medicine_id,
        "dose": row.dose,
        "logged_at": _iso(row.logged_at),
        "logged_by_id": row.logged_by_id,
        "logged_by_name": row.logged_by_name or "",
        "created_at": _iso(row.created_at),
    }


def medicines_payload(db: Session, child_id: int, role: str) -> Dict[str, Any]:
    medicines: Any = (
        db.query(CareMedicine).filter(CareMedicine.child_id == child_id).order_by(CareMedicine.id).all()
    )
    logs: Any = (
        db.query(CareDoseLog)
        .filter(CareDoseLog.child_id == child_id)
        .order_by(CareDoseLog.logged_at.desc(), CareDoseLog.id.desc())
        .all()
    )
    allergies: Any = (
        db.query(CareAllergy)
        .filter(CareAllergy.child_id == child_id, CareAllergy.is_medicine_allergy == True)  # noqa: E712
        .order_by(CareAllergy.id)
        .all()
    )
    return {
        "child_id": child_id,
        "medicines": [medicine_dict(row) for row in medicines],
        "logs": [dose_log_dict(row) for row in logs],
        "medicine_allergies": [allergy_dict(row) for row in allergies],
        "permissions": {
            "can_edit": can_edit_care(role),
            "can_log_medicines": can_log_medicines(role),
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


def _medicine_for_child(db: Session, child_id: int, medicine_id: int) -> Any:
    return db.query(CareMedicine).filter(
        CareMedicine.id == medicine_id, CareMedicine.child_id == child_id
    ).first()


def _dose_warning(db: Session, medicine: Any, logged_at: datetime) -> Optional[JSONResponse]:
    logged_col: Any = CareDoseLog.logged_at
    last: Any = (
        db.query(CareDoseLog)
        .filter(CareDoseLog.medicine_id == medicine.id, logged_col <= logged_at)
        .order_by(logged_col.desc(), CareDoseLog.id.desc())
        .first()
    )
    window_start = logged_at - DAY
    count = (
        db.query(CareDoseLog)
        .filter(
            CareDoseLog.medicine_id == medicine.id,
            logged_col > window_start,
            logged_col <= logged_at,
        )
        .count()
    )
    reason = None
    if last is not None and timedelta(0) <= (logged_at - last.logged_at) < FOUR_HOURS:
        reason = "within_4h"
    elif count >= (medicine.max_in_24h or 1):
        reason = "max_24h_reached"
    if reason is None:
        return None
    detail = (
        "A dose was already logged in the last 4 hours."
        if reason == "within_4h"
        else "This medicine has already reached its 24 hour limit."
    )
    return error_response(
        status.HTTP_409_CONFLICT,
        detail,
        "double_dose_warning",
        reason=reason,
        last_log=dose_log_dict(last) if last is not None else None,
        doses_in_24h=count,
        max_in_24h=medicine.max_in_24h,
    )


@router.get("", response_model=None)
def get_medicines(
    child_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Medicines, dose logs and medicine allergies for this child."""
    require_verified(current_user)
    loaded = _load_care(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, role = loaded
    return medicines_payload(db, child.id, role)


@router.post("", status_code=status.HTTP_201_CREATED, response_model=None)
def create_medicine(
    child_id: int,
    data: MedicineCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    loaded = _editor(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, _role = loaded
    row = CareMedicine(
        child_id=child.id,
        name=data.name.strip(),
        dose=data.dose.strip(),
        schedule_type=data.schedule_type,
        scheduled_time=data.scheduled_time.strip() if data.scheduled_time else None,
        max_in_24h=data.max_in_24h,
        prescribed_by=data.prescribed_by.strip() if data.prescribed_by else None,
        notify_parents=data.notify_parents,
        show_on_lighthouse=data.show_on_lighthouse,
        archived=False,
        icon_key=data.icon_key.strip() or "medicine",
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
        skip_id=current_user.id,
        category="care",
        kind="medicine_added",
        title="Medicine added",
        body=f"{row.name} {row.dose}",
        href="/(tabs)/care/medicines",
        actor_id=current_user.id,
        data={"medicine_id": row.id},
    )
    log_care_event(
        db,
        child.id,
        current_user,
        "medicine_created",
        f"{actor_name(current_user) or 'Someone'} added {row.name}",
        row.dose or "",
    )
    return JSONResponse(medicine_dict(row), status_code=status.HTTP_201_CREATED)


@router.patch("/{medicine_id}", response_model=None)
def update_medicine(
    child_id: int,
    medicine_id: int,
    data: MedicineUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    loaded = _editor(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, _role = loaded
    row = _medicine_for_child(db, child.id, medicine_id)
    if row is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Medicine not found", "medicine_not_found")
    changes = data.model_dump(exclude_unset=True)
    if not changes:
        return error_response(status.HTTP_400_BAD_REQUEST, "Nothing to change", "nothing_to_change")
    for field in ("name", "dose", "icon_key"):
        if field in changes and changes[field] is None:
            return error_response(status.HTTP_400_BAD_REQUEST, "Name, dose and icon are required.", "field_required")
    for field, value in changes.items():
        if isinstance(value, str):
            value = value.strip()
            if field in ("scheduled_time", "prescribed_by"):
                value = value or None
        setattr(row, field, value)
    row.updated_at = _now()
    try:
        db.commit()
    except Exception:
        return _save_failed(db)
    db.refresh(row)
    log_care_event(
        db,
        child.id,
        current_user,
        "medicine_updated",
        f"{actor_name(current_user) or 'Someone'} updated {row.name}",
        row.dose or "",
    )
    return medicine_dict(row)


@router.delete("/{medicine_id}", response_model=None)
def archive_medicine(
    child_id: int,
    medicine_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Archive the medicine. Dose history stays."""
    require_verified(current_user)
    loaded = _editor(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, _role = loaded
    row = _medicine_for_child(db, child.id, medicine_id)
    if row is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Medicine not found", "medicine_not_found")
    row.archived = True
    row.updated_at = _now()
    try:
        db.commit()
    except Exception:
        return _save_failed(db)
    db.refresh(row)
    return medicine_dict(row)


@router.post("/{medicine_id}/doses", status_code=status.HTTP_201_CREATED, response_model=None)
def log_dose(
    child_id: int,
    medicine_id: int,
    data: DoseLogCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Log a dose. Warns on a second dose within 4 hours or over the 24 hour max unless force is true."""
    require_verified(current_user)
    loaded = _load_care(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, role = loaded
    if not can_log_medicines(role):
        return error_response(status.HTTP_403_FORBIDDEN, "Only parents and carers can log a dose", "forbidden")
    medicine = _medicine_for_child(db, child.id, medicine_id)
    if medicine is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Medicine not found", "medicine_not_found")
    if medicine.archived:
        return error_response(status.HTTP_400_BAD_REQUEST, "This medicine is archived.", "medicine_archived")
    logged_at = _naive_logged_at(data.logged_at)
    if not data.force:
        warning = _dose_warning(db, medicine, logged_at)
        if warning:
            return warning
    dose = (data.dose or "").strip() or medicine.dose
    user: Any = current_user
    row = CareDoseLog(
        child_id=child.id,
        medicine_id=medicine.id,
        dose=dose,
        logged_at=logged_at,
        logged_by_id=user.id,
        logged_by_name=_logger_name(user),
        created_at=_now(),
    )
    db.add(row)
    try:
        db.commit()
    except Exception:
        return _save_failed(db)
    db.refresh(row)
    if medicine.notify_parents:
        safe_notify(
            notify_circle,
            db,
            child,
            skip_id=user.id,
            category="care",
            kind="dose_logged",
            title="Dose logged",
            body=f"{row.logged_by_name or 'Someone'} logged {medicine.name}.",
            href="/(tabs)/care/medicines/history",
            actor_id=user.id,
            data={"medicine_id": medicine.id, "dose_id": row.id},
        )
    return JSONResponse(dose_log_dict(row), status_code=status.HTTP_201_CREATED)


@router.delete("/{medicine_id}/doses/{log_id}", response_model=None)
def delete_dose(
    child_id: int,
    medicine_id: int,
    log_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    loaded = _editor(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, _role = loaded
    medicine = _medicine_for_child(db, child.id, medicine_id)
    if medicine is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Medicine not found", "medicine_not_found")
    row: Any = db.query(CareDoseLog).filter(
        CareDoseLog.id == log_id,
        CareDoseLog.child_id == child.id,
        CareDoseLog.medicine_id == medicine.id,
    ).first()
    if row is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Dose log not found", "dose_log_not_found")
    db.delete(row)
    try:
        db.commit()
    except Exception:
        return _save_failed(db)
    return {"detail": "Dose log deleted", "id": log_id}
