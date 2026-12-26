"""Seizure plan for My Care. Separate from Lighthouse emergency steps.

Anyone with a Care role can read. Only owner and parent can replace the plan.
"""
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple, Union

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from db.models import CareEmergencyContact, CareMedicine, CareSeizurePlan, User, get_db
from routers.care_lighthouse import contact_dict
from routers.child import require_verified
from schemas.care_seizure_plan import SeizurePlanReplace
from utils.auth import get_current_user
from utils.care_access import can_edit_care, require_care_child, require_care_editor
from utils.care_events import actor_name, log_care_event
from utils.errors import error_response

router = APIRouter(prefix="/api/care/children/{child_id}/seizure-plan")


def _iso(value: Any) -> Optional[str]:
    return value.isoformat() if value else None


def _looks_like(value: Any) -> List[str]:
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def _steps(value: Any) -> List[Dict[str, str]]:
    rows: List[Dict[str, str]] = []
    if not isinstance(value, list):
        return rows
    for item in value:
        if isinstance(item, dict):
            title = str(item.get("title") or "").strip()
            detail = str(item.get("detail") or "").strip()
        else:
            title = str(item).strip()
            detail = ""
        if title:
            rows.append({"title": title, "detail": detail})
    return rows


def _rescue_medicine(db: Session, child_id: int, medicine_id: Optional[int]) -> Optional[Dict[str, Any]]:
    if not medicine_id:
        return None
    row: Any = db.query(CareMedicine).filter(
        CareMedicine.id == medicine_id, CareMedicine.child_id == child_id
    ).first()
    if row is None:
        return None
    return {"id": row.id, "name": row.name, "dose": row.dose}


def seizure_plan_payload(db: Session, child_id: int, role: str) -> Dict[str, Any]:
    row: Any = db.query(CareSeizurePlan).filter(CareSeizurePlan.child_id == child_id).first()
    contacts: Any = (
        db.query(CareEmergencyContact)
        .filter(CareEmergencyContact.child_id == child_id)
        .order_by(CareEmergencyContact.sort_order, CareEmergencyContact.id)
        .all()
    )
    return {
        "exists": row is not None,
        "banner_title": (row.banner_title or "") if row else "",
        "banner_body": (row.banner_body or "") if row else "",
        "looks_like": _looks_like(row.looks_like) if row else [],
        "steps": _steps(row.steps) if row else [],
        "medicine_location": (row.medicine_location or "") if row else "",
        "rescue_medicine": _rescue_medicine(db, child_id, row.rescue_medicine_id) if row else None,
        "emergency_contacts": [contact_dict(item) for item in contacts],
        "updated_at": _iso(row.updated_at) if row else None,
        "permissions": {"can_edit": can_edit_care(role)},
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


@router.get("", response_model=None)
def get_seizure_plan(
    child_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    loaded = _load_care(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, role = loaded
    return seizure_plan_payload(db, child.id, role)


@router.put("", response_model=None)
def replace_seizure_plan(
    child_id: int,
    data: SeizurePlanReplace,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    loaded = _editor(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, role = loaded
    if len(data.steps) > 10:
        return error_response(status.HTTP_400_BAD_REQUEST, "A seizure plan can have at most 10 steps.", "too_many_steps")
    rescue_id = data.rescue_medicine_id
    if rescue_id is not None:
        medicine: Any = db.query(CareMedicine).filter(
            CareMedicine.id == rescue_id, CareMedicine.child_id == child.id
        ).first()
        if medicine is None:
            return error_response(status.HTTP_404_NOT_FOUND, "Medicine not found", "medicine_not_found")
    row: Any = db.query(CareSeizurePlan).filter(CareSeizurePlan.child_id == child.id).first()
    now = datetime.now()
    steps = [{"title": step.title, "detail": step.detail} for step in data.steps]
    if row is None:
        row = CareSeizurePlan(
            child_id=child.id,
            banner_title=data.banner_title,
            banner_body=data.banner_body,
            looks_like=data.looks_like,
            steps=steps,
            medicine_location=data.medicine_location,
            rescue_medicine_id=rescue_id,
            updated_by_id=current_user.id,
            created_at=now,
            updated_at=now,
        )
        db.add(row)
    else:
        row.banner_title = data.banner_title
        row.banner_body = data.banner_body
        row.looks_like = data.looks_like
        row.steps = steps
        row.medicine_location = data.medicine_location
        row.rescue_medicine_id = rescue_id
        row.updated_by_id = current_user.id
        row.updated_at = now
    try:
        db.commit()
    except Exception:
        return _save_failed(db)
    db.refresh(row)
    log_care_event(
        db,
        child.id,
        current_user,
        "seizure_plan_updated",
        f"{actor_name(current_user) or 'Someone'} updated Seizure plan",
    )
    return seizure_plan_payload(db, child.id, role)

