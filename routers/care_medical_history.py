"""Medical history: conditions, past appointments, and doctors.

Reuses care_allergies, care_emergency_contacts, GP on care_lighthouses, and
day_items where kind is APPOINTMENT. Anyone with a Care role can read.
Only owner and parent can change records.
"""
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple, Union

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from db.models import (
    CareAllergy,
    CareCondition,
    CareEmergencyContact,
    CareLighthouse,
    DayItem,
    User,
    get_db,
)
from routers.care_lighthouse import ensure_lighthouse_from_profile
from routers.child import require_verified
from schemas.care_medical_history import ConditionCreate, ConditionUpdate, VisitOutcomeUpdate
from utils.auth import get_current_user
from utils.care_access import can_edit_care, require_care_child, require_care_editor
from utils.care_events import actor_name, log_care_event
from utils.errors import error_response

router = APIRouter(prefix="/api/care/children/{child_id}/medical-history")


def _iso(value: Any) -> Optional[str]:
    return value.isoformat() if value else None


def condition_dict(row: Any) -> Dict[str, Any]:
    return {
        "id": row.id,
        "child_id": row.child_id,
        "name": row.name,
        "note": row.note or "",
        "kind": row.kind or "condition",
        "sort_order": row.sort_order or 0,
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
    }


def _allergy_detail(row: Any) -> str:
    severity = (row.severity or "").strip()
    note = (row.note or "").strip()
    if severity and note:
        return f"{severity} · {note}"
    return severity or note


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


def _history_title(user: Any) -> str:
    return f"{actor_name(user) or 'Someone'} updated Medical history"


def medical_history_payload(db: Session, child: Any, role: str) -> Dict[str, Any]:
    ensure_lighthouse_from_profile(db, child)
    conditions: Any = (
        db.query(CareCondition)
        .filter(CareCondition.child_id == child.id)
        .order_by(CareCondition.sort_order, CareCondition.id)
        .all()
    )
    allergies: Any = (
        db.query(CareAllergy).filter(CareAllergy.child_id == child.id).order_by(CareAllergy.id).all()
    )
    notes: List[Dict[str, Any]] = []
    for row in conditions:
        notes.append({
            "source": "condition",
            "id": row.id,
            "name": row.name,
            "detail": row.note or "",
            "kind": row.kind or "condition",
        })
    for row in allergies:
        notes.append({
            "source": "allergy",
            "id": row.id,
            "name": row.name,
            "detail": _allergy_detail(row),
        })
    today = date.today()
    visits: Any = (
        db.query(DayItem)
        .filter(
            DayItem.child_id == child.id,
            DayItem.kind == "APPOINTMENT",
            DayItem.on_date != None,  # noqa: E711
            DayItem.on_date < today,
        )
        .order_by(DayItem.on_date.desc(), DayItem.id.desc())
        .all()
    )
    contacts: Any = (
        db.query(CareEmergencyContact)
        .filter(CareEmergencyContact.child_id == child.id)
        .order_by(CareEmergencyContact.sort_order, CareEmergencyContact.id)
        .all()
    )
    doctors: List[Dict[str, Any]] = [
        {
            "id": row.id,
            "name": row.name,
            "role": row.role,
            "clinic": row.clinic,
            "phone": row.phone,
        }
        for row in contacts
    ]
    light: Any = db.query(CareLighthouse).filter(CareLighthouse.child_id == child.id).first()
    if light is not None and (light.gp_name or "").strip():
        doctors.append({
            "id": None,
            "name": light.gp_name.strip(),
            "role": "GP",
            "clinic": None,
            "phone": light.gp_phone or "",
        })
    return {
        "child_id": child.id,
        "role": role,
        "permissions": {"can_edit": can_edit_care(role)},
        "conditions_and_notes": notes,
        "past_visits": [
            {
                "id": row.id,
                "title": row.title,
                "date_iso": row.on_date.isoformat() if row.on_date else None,
                "outcome": row.outcome,
                "with_name": row.with_name,
            }
            for row in visits
        ],
        "doctors": doctors,
    }


@router.get("", response_model=None)
def get_medical_history(
    child_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    loaded = _load_care(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, role = loaded
    return medical_history_payload(db, child, role)


@router.post("/conditions", status_code=status.HTTP_201_CREATED, response_model=None)
def create_condition(
    child_id: int,
    data: ConditionCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    loaded = _editor(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, _role = loaded
    row = CareCondition(
        child_id=child.id,
        name=data.name,
        note=data.note or "",
        kind=data.kind,
        sort_order=data.sort_order,
    )
    db.add(row)
    try:
        db.commit()
    except Exception:
        return _save_failed(db)
    db.refresh(row)
    log_care_event(db, child.id, current_user, "condition_updated", _history_title(current_user), row.name)
    return JSONResponse(condition_dict(row), status_code=status.HTTP_201_CREATED)


@router.patch("/conditions/{condition_id}", response_model=None)
def update_condition(
    child_id: int,
    condition_id: int,
    data: ConditionUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    loaded = _editor(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, _role = loaded
    row: Any = db.query(CareCondition).filter(
        CareCondition.id == condition_id, CareCondition.child_id == child.id
    ).first()
    if row is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Condition not found", "condition_not_found")
    changes = data.model_dump(exclude_unset=True)
    if not changes:
        return error_response(status.HTTP_400_BAD_REQUEST, "Nothing to change", "nothing_to_change")
    for field, value in changes.items():
        setattr(row, field, value)
    row.updated_at = datetime.now()
    try:
        db.commit()
    except Exception:
        return _save_failed(db)
    db.refresh(row)
    log_care_event(db, child.id, current_user, "condition_updated", _history_title(current_user), row.name)
    return condition_dict(row)


@router.delete("/conditions/{condition_id}", response_model=None)
def delete_condition(
    child_id: int,
    condition_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    loaded = _editor(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, _role = loaded
    row: Any = db.query(CareCondition).filter(
        CareCondition.id == condition_id, CareCondition.child_id == child.id
    ).first()
    if row is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Condition not found", "condition_not_found")
    name = row.name
    db.delete(row)
    try:
        db.commit()
    except Exception:
        return _save_failed(db)
    log_care_event(db, child.id, current_user, "condition_updated", _history_title(current_user), name)
    return {"detail": "Condition deleted", "id": condition_id}


@router.patch("/visits/{day_item_id}", response_model=None)
def update_visit_outcome(
    child_id: int,
    day_item_id: int,
    data: VisitOutcomeUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    loaded = _editor(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, _role = loaded
    row: Any = db.query(DayItem).filter(
        DayItem.id == day_item_id,
        DayItem.child_id == child.id,
        DayItem.kind == "APPOINTMENT",
    ).first()
    if row is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Visit not found", "visit_not_found")
    row.outcome = data.outcome
    row.updated_at = datetime.now()
    try:
        db.commit()
    except Exception:
        return _save_failed(db)
    db.refresh(row)
    log_care_event(
        db, child.id, current_user, "condition_updated", _history_title(current_user), row.title or ""
    )
    return {
        "id": row.id,
        "title": row.title,
        "date_iso": row.on_date.isoformat() if row.on_date else None,
        "outcome": row.outcome,
        "with_name": row.with_name,
    }
