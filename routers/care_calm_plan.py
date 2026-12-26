"""Calm plan: signs, what helps, phrases, and Pip's child-mode cards.

Anyone with a Care role can read. Parents edit. GET /pip is safe in Child Mode
and returns only the what_helps rows marked show_on_pip.
"""
import uuid
from typing import Any, Dict, List, Optional, Tuple, Union

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from db.models import CareCalmPlan, User, _now, get_db
from routers.child import require_verified
from schemas.care_calm_plan import CalmPlanUpdate
from utils.auth import get_current_user
from utils.care_access import can_edit_care, require_care_child, require_care_editor
from utils.errors import error_response

router = APIRouter(prefix="/api/care/children/{child_id}/calm-plan")

LIST_FIELDS = ("signs", "what_helps", "try_saying")
PREFIXES = {"signs": "sign", "what_helps": "help", "try_saying": "say"}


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


def calm_plan_payload(db: Session, child_id: int, role: str) -> Dict[str, Any]:
    row: Any = db.query(CareCalmPlan).filter(CareCalmPlan.child_id == child_id).first()
    return {
        "child_id": child_id,
        "signs": (row.signs or []) if row else [],
        "what_helps": (row.what_helps or []) if row else [],
        "try_saying": (row.try_saying or []) if row else [],
        "please_dont": row.please_dont if row else "",
        "updated_at": _iso(row.updated_at) if row else None,
        "permissions": {"can_edit": can_edit_care(role)},
    }


def pip_items(db: Session, child_id: int) -> List[Dict[str, Any]]:
    row: Any = db.query(CareCalmPlan).filter(CareCalmPlan.child_id == child_id).first()
    items = []
    for item in (row.what_helps or []) if row else []:
        if not item.get("show_on_pip"):
            continue
        items.append({
            "id": item.get("id"),
            "title": item.get("title") or "",
            "child_caption": item.get("child_caption") or "",
            "icon": item.get("icon"),
        })
    return items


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


def _upsert(db: Session, child_id: int, user_id: int, data: CalmPlanUpdate) -> Union[Dict[str, Any], JSONResponse]:
    changes = data.model_dump(exclude_unset=True)
    if not changes:
        return error_response(status.HTTP_400_BAD_REQUEST, "Nothing to change", "nothing_to_change")
    row: Any = db.query(CareCalmPlan).filter(CareCalmPlan.child_id == child_id).first()
    if row is None:
        row = CareCalmPlan(child_id=child_id, signs=[], what_helps=[], try_saying=[], please_dont="")
        db.add(row)
    for field, value in changes.items():
        if field in LIST_FIELDS:
            setattr(row, field, _with_ids(value or [], PREFIXES[field]))
        elif field == "please_dont":
            row.please_dont = (value or "").strip() if isinstance(value, str) or value is None else ""
        else:
            setattr(row, field, value)
    row.updated_by_id = user_id
    row.updated_at = _now()
    try:
        db.commit()
    except Exception:
        return _save_failed(db)
    db.refresh(row)
    return row


@router.get("", response_model=None)
def get_calm_plan(
    child_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Full calm plan. Empty lists and string when nothing has been saved yet."""
    require_verified(current_user)
    loaded = _load_care(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, role = loaded
    return calm_plan_payload(db, child.id, role)


@router.get("/pip", response_model=None)
def get_calm_plan_pip(
    child_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Child-mode cards: only what_helps rows with show_on_pip."""
    require_verified(current_user)
    loaded = _load_care(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, _role = loaded
    return {"child_id": child.id, "items": pip_items(db, child.id)}


@router.put("", response_model=None)
@router.patch("", response_model=None)
def update_calm_plan(
    child_id: int,
    data: CalmPlanUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Create or update the calm plan. Parents only."""
    require_verified(current_user)
    loaded = _editor(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, role = loaded
    user: Any = current_user
    saved = _upsert(db, child.id, user.id, data)
    if isinstance(saved, JSONResponse):
        return saved
    return calm_plan_payload(db, child.id, role)

