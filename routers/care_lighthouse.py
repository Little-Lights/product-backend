"""His Lighthouse and Medical: bio, sensory, talk, allergies, GP, emergency steps and contacts.

Anyone with a Care role can read. Only owner and parent can change these records.
Carers and therapists can view. Child mode never reaches these routes.
"""
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple, Union

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from db.models import (
    CareAllergy,
    CareEmergencyContact,
    CareEmergencyStep,
    CareLighthouse,
    User,
    get_db,
)
from routers.child import require_verified
from schemas.care_lighthouse import (
    AllergyCreate,
    AllergyUpdate,
    ContactCreate,
    ContactUpdate,
    EmergencyStepsReplace,
    LighthouseUpdate,
)
from utils.auth import get_current_user
from utils.care_access import can_edit_care, can_log_medicines, require_care_child, require_care_editor
from utils.errors import error_response

router = APIRouter(prefix="/api/care/children/{child_id}")

LIGHTHOUSE_FIELDS = (
    "bio",
    "things_loved",
    "sensory_and_comfort",
    "daily_care_and_aids",
    "communication",
    "phrases",
    "talk_guidance",
    "gp_name",
    "gp_phone",
)
LIST_FIELDS = ("things_loved", "sensory_and_comfort", "daily_care_and_aids", "communication", "phrases")
TEXT_FIELDS = ("bio", "talk_guidance", "gp_name", "gp_phone")


def _iso(value: Any) -> Optional[str]:
    return value.isoformat() if value else None


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def _with_ids(items: List[Dict[str, Any]], prefix: str) -> List[Dict[str, Any]]:
    filled = []
    for item in items:
        row = dict(item)
        if not row.get("id"):
            row["id"] = _new_id(prefix)
        filled.append(row)
    return filled


def _updated_by_name(db: Session, user_id: Optional[int]) -> str:
    if not user_id:
        return ""
    account: Any = db.query(User).filter(User.id == user_id).first()
    profile = account.profile if account else None
    return (profile.name if profile and profile.name else "") or ""


def allergy_dict(row: Any) -> Dict[str, Any]:
    return {
        "id": row.id,
        "child_id": row.child_id,
        "name": row.name,
        "severity": row.severity,
        "note": row.note or "",
        "is_food_allergy": bool(row.is_food_allergy),
        "is_medicine_allergy": bool(row.is_medicine_allergy),
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
    }


def step_dict(row: Any) -> Dict[str, Any]:
    return {
        "id": row.id,
        "child_id": row.child_id,
        "step_order": row.step_order,
        "text": row.text,
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
    }


def contact_dict(row: Any) -> Dict[str, Any]:
    return {
        "id": row.id,
        "child_id": row.child_id,
        "name": row.name,
        "role": row.role,
        "phone": row.phone,
        "sort_order": row.sort_order,
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
    }


def lighthouse_payload(db: Session, child_id: int, role: str) -> Dict[str, Any]:
    row: Any = db.query(CareLighthouse).filter(CareLighthouse.child_id == child_id).first()
    allergies: Any = (
        db.query(CareAllergy).filter(CareAllergy.child_id == child_id).order_by(CareAllergy.id).all()
    )
    steps: Any = (
        db.query(CareEmergencyStep)
        .filter(CareEmergencyStep.child_id == child_id)
        .order_by(CareEmergencyStep.step_order, CareEmergencyStep.id)
        .all()
    )
    contacts: Any = (
        db.query(CareEmergencyContact)
        .filter(CareEmergencyContact.child_id == child_id)
        .order_by(CareEmergencyContact.sort_order, CareEmergencyContact.id)
        .all()
    )
    return {
        "child_id": child_id,
        "bio": row.bio if row else "",
        "things_loved": (row.things_loved or []) if row else [],
        "sensory_and_comfort": (row.sensory_and_comfort or []) if row else [],
        "daily_care_and_aids": (row.daily_care_and_aids or []) if row else [],
        "communication": (row.communication or []) if row else [],
        "phrases": (row.phrases or []) if row else [],
        "talk_guidance": row.talk_guidance if row else "",
        "allergies": [allergy_dict(item) for item in allergies],
        "emergency_steps": [step_dict(item) for item in steps],
        "gp": {
            "name": row.gp_name if row else "",
            "phone": row.gp_phone if row else "",
        },
        "emergency_contacts": [contact_dict(item) for item in contacts],
        "updated_at": _iso(row.updated_at) if row else None,
        "updated_by": _updated_by_name(db, row.updated_by_id) if row else "",
        "permissions": {
            "can_edit": can_edit_care(role),
            "can_log_medicines": can_log_medicines(role),
        },
    }


def _load_care(db: Session, user: Any, child_id: int) -> Union[Tuple[Any, str], JSONResponse]:
    return require_care_child(db, user, child_id)


def _editor(db: Session, user: Any, child_id: int) -> Union[Tuple[Any, str], JSONResponse]:
    loaded = _load_care(db, user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, role = loaded
    denied = require_care_editor(role)
    if denied:
        return denied
    return child, role


def _stale(expected: Optional[str], current: Optional[datetime]) -> bool:
    if expected is None:
        return False
    if current is None:
        return True
    if current.isoformat() == expected:
        return False
    try:
        parsed = datetime.fromisoformat(expected.replace("Z", "+00:00"))
    except ValueError:
        return True
    if parsed.tzinfo is not None:
        parsed = parsed.replace(tzinfo=None)
    return current != parsed


def _save_failed(db: Session) -> JSONResponse:
    db.rollback()
    return error_response(status.HTTP_400_BAD_REQUEST, "Could not save that. Please try again.", "save_failed")


@router.get("/lighthouse", response_model=None)
def get_lighthouse(
    child_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Full Lighthouse record. Empty lists and strings when nothing has been saved yet."""
    require_verified(current_user)
    loaded = _load_care(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, role = loaded
    return lighthouse_payload(db, child.id, role)


@router.patch("/lighthouse", response_model=None)
def update_lighthouse(
    child_id: int,
    data: LighthouseUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Create or update the Lighthouse profile. Parents only. Optional expected_updated_at avoids silent overwrites."""
    require_verified(current_user)
    loaded = _editor(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, role = loaded
    changes = data.model_dump(exclude_unset=True)
    expected = changes.pop("expected_updated_at", None)
    if not changes:
        return error_response(status.HTTP_400_BAD_REQUEST, "Nothing to change", "nothing_to_change")
    row: Any = db.query(CareLighthouse).filter(CareLighthouse.child_id == child.id).first()
    if _stale(expected, row.updated_at if row else None):
        return error_response(
            status.HTTP_409_CONFLICT,
            "Someone else saved this Lighthouse first. Here is the latest copy.",
            "conflict",
            lighthouse=lighthouse_payload(db, child.id, role),
        )
    if row is None:
        row = CareLighthouse(
            child_id=child.id,
            bio="",
            things_loved=[],
            sensory_and_comfort=[],
            daily_care_and_aids=[],
            communication=[],
            phrases=[],
            talk_guidance="",
            gp_name="",
            gp_phone="",
        )
        db.add(row)
    prefixes = {
        "things_loved": "love",
        "sensory_and_comfort": "sensory",
        "daily_care_and_aids": "aid",
        "communication": "talk",
        "phrases": "phrase",
    }
    for field, value in changes.items():
        if field not in LIGHTHOUSE_FIELDS:
            continue
        if field in LIST_FIELDS:
            setattr(row, field, _with_ids(value or [], prefixes[field]))
        elif field in TEXT_FIELDS:
            setattr(row, field, (value or "").strip() if isinstance(value, str) or value is None else value)
        else:
            setattr(row, field, value)
    row.updated_by_id = current_user.id
    row.updated_at = datetime.now()
    try:
        db.commit()
    except Exception:
        return _save_failed(db)
    db.refresh(row)
    return lighthouse_payload(db, child.id, role)


@router.post("/allergies", status_code=status.HTTP_201_CREATED, response_model=None)
def create_allergy(
    child_id: int,
    data: AllergyCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    loaded = _editor(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, _role = loaded
    allergy = CareAllergy(
        child_id=child.id,
        name=data.name.strip(),
        severity=data.severity,
        note=(data.note or "").strip(),
        is_food_allergy=data.is_food_allergy,
        is_medicine_allergy=data.is_medicine_allergy,
    )
    db.add(allergy)
    try:
        db.commit()
    except Exception:
        return _save_failed(db)
    db.refresh(allergy)
    return JSONResponse(allergy_dict(allergy), status_code=status.HTTP_201_CREATED)


@router.patch("/allergies/{allergy_id}", response_model=None)
def update_allergy(
    child_id: int,
    allergy_id: int,
    data: AllergyUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    loaded = _editor(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, _role = loaded
    allergy: Any = db.query(CareAllergy).filter(
        CareAllergy.id == allergy_id, CareAllergy.child_id == child.id
    ).first()
    if allergy is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Allergy not found", "allergy_not_found")
    changes = data.model_dump(exclude_unset=True)
    if not changes:
        return error_response(status.HTTP_400_BAD_REQUEST, "Nothing to change", "nothing_to_change")
    if "name" in changes and changes["name"] is None:
        return error_response(status.HTTP_400_BAD_REQUEST, "An allergy needs a name.", "name_required")
    for field, value in changes.items():
        setattr(allergy, field, value.strip() if isinstance(value, str) else value)
    allergy.updated_at = datetime.now()
    try:
        db.commit()
    except Exception:
        return _save_failed(db)
    db.refresh(allergy)
    return allergy_dict(allergy)


@router.delete("/allergies/{allergy_id}", response_model=None)
def delete_allergy(
    child_id: int,
    allergy_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    loaded = _editor(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, _role = loaded
    allergy: Any = db.query(CareAllergy).filter(
        CareAllergy.id == allergy_id, CareAllergy.child_id == child.id
    ).first()
    if allergy is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Allergy not found", "allergy_not_found")
    db.delete(allergy)
    try:
        db.commit()
    except Exception:
        return _save_failed(db)
    return {"detail": "Allergy deleted", "id": allergy_id}


@router.put("/emergency-steps", response_model=None)
def replace_emergency_steps(
    child_id: int,
    data: EmergencyStepsReplace,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Send the full ordered step list. Replaces every existing step in one transaction."""
    require_verified(current_user)
    loaded = _editor(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, _role = loaded
    db.query(CareEmergencyStep).filter(CareEmergencyStep.child_id == child.id).delete(synchronize_session=False)
    now = datetime.now()
    saved = []
    for index, step in enumerate(data.steps):
        row = CareEmergencyStep(
            child_id=child.id,
            step_order=index,
            text=step.text.strip(),
            created_at=now,
            updated_at=now,
        )
        db.add(row)
        saved.append(row)
    try:
        db.commit()
    except Exception:
        return _save_failed(db)
    for row in saved:
        db.refresh(row)
    return {"child_id": child.id, "emergency_steps": [step_dict(row) for row in saved]}


@router.post("/contacts", status_code=status.HTTP_201_CREATED, response_model=None)
def create_contact(
    child_id: int,
    data: ContactCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    loaded = _editor(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, _role = loaded
    contact = CareEmergencyContact(
        child_id=child.id,
        name=data.name.strip(),
        role=data.role.strip(),
        phone=data.phone.strip(),
        sort_order=data.sort_order,
    )
    db.add(contact)
    try:
        db.commit()
    except Exception:
        return _save_failed(db)
    db.refresh(contact)
    return JSONResponse(contact_dict(contact), status_code=status.HTTP_201_CREATED)


@router.patch("/contacts/{contact_id}", response_model=None)
def update_contact(
    child_id: int,
    contact_id: int,
    data: ContactUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    loaded = _editor(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, _role = loaded
    contact: Any = db.query(CareEmergencyContact).filter(
        CareEmergencyContact.id == contact_id, CareEmergencyContact.child_id == child.id
    ).first()
    if contact is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Contact not found", "contact_not_found")
    changes = data.model_dump(exclude_unset=True)
    if not changes:
        return error_response(status.HTTP_400_BAD_REQUEST, "Nothing to change", "nothing_to_change")
    for field, value in changes.items():
        if value is None and field in ("name", "role", "phone"):
            return error_response(status.HTTP_400_BAD_REQUEST, "Name, role and phone are required.", "field_required")
        setattr(contact, field, value.strip() if isinstance(value, str) else value)
    contact.updated_at = datetime.now()
    try:
        db.commit()
    except Exception:
        return _save_failed(db)
    db.refresh(contact)
    return contact_dict(contact)


@router.delete("/contacts/{contact_id}", response_model=None)
def delete_contact(
    child_id: int,
    contact_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    loaded = _editor(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, _role = loaded
    contact: Any = db.query(CareEmergencyContact).filter(
        CareEmergencyContact.id == contact_id, CareEmergencyContact.child_id == child.id
    ).first()
    if contact is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Contact not found", "contact_not_found")
    db.delete(contact)
    try:
        db.commit()
    except Exception:
        return _save_failed(db)
    return {"detail": "Contact deleted", "id": contact_id}
