"""Daily and weekly observation logs for a child.

Anyone with a Care role can read. Parents create, edit, and delete.
One daily log per calendar day, and one weekly log per Monday-Sunday week.
"""
import re
from datetime import date, datetime, timedelta
from typing import Any, Dict, Optional, Tuple, Union

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from db.models import CareObservation, User, _now, get_db
from routers.child import require_verified
from schemas.care_observations import ObservationCreate, ObservationUpdate
from utils.auth import get_current_user
from utils.care_access import can_edit_care, require_care_child, require_care_editor
from utils.errors import error_response
from utils.notify import notify_circle, safe_notify

router = APIRouter(prefix="/api/care/children/{child_id}/observations")

DATE_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}$")
KINDS = ("daily", "weekly")


def _iso(value: Any) -> Optional[str]:
    return value.isoformat() if value else None


def _author_name(user: Any) -> str:
    profile = user.profile
    if profile is not None and profile.name:
        return profile.name
    return user.email or ""


def _parse_day(value: Optional[str]) -> Optional[date]:
    if not value or not DATE_ISO.fullmatch(value):
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        return None


def _monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _period_start(kind: str, raw: Optional[str]) -> Union[str, JSONResponse]:
    day = _parse_day(raw) if raw else date.today()
    if raw and day is None:
        return error_response(status.HTTP_400_BAD_REQUEST, "period_start must be YYYY-MM-DD", "bad_date")
    if day is None:
        day = date.today()
    if kind == "weekly":
        day = _monday(day)
    return day.isoformat()


def observation_dict(row: Any) -> Dict[str, Any]:
    return {
        "id": row.id,
        "child_id": row.child_id,
        "kind": row.kind,
        "period_start": row.period_start,
        "mood": row.mood,
        "sleep": row.sleep,
        "communication": row.communication,
        "meals": row.meals,
        "behaviour": row.behaviour,
        "note": row.note or "",
        "author_id": row.author_id,
        "author_name": row.author_name or "",
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
    }


def _load_care(db: Session, user: Any, child_id: int) -> Union[Tuple[Any, str], JSONResponse]:
    return require_care_child(db, user, child_id, permission="notes")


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


def _row(db: Session, child_id: int, observation_id: int) -> Any:
    return (
        db.query(CareObservation)
        .filter(CareObservation.id == observation_id, CareObservation.child_id == child_id)
        .first()
    )


@router.get("", response_model=None)
def list_observations(
    child_id: int,
    kind: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    loaded = _load_care(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, role = loaded
    if kind is not None and kind not in KINDS:
        return error_response(status.HTTP_400_BAD_REQUEST, "kind must be daily or weekly", "bad_kind")
    query = db.query(CareObservation).filter(CareObservation.child_id == child.id)
    if kind:
        query = query.filter(CareObservation.kind == kind)
    rows: Any = query.order_by(
        CareObservation.period_start.desc(),
        CareObservation.created_at.desc(),
        CareObservation.id.desc(),
    ).all()
    return {
        "child_id": child.id,
        "observations": [observation_dict(row) for row in rows],
        "permissions": {"can_edit": can_edit_care(role)},
    }


@router.get("/{observation_id}", response_model=None)
def get_observation(
    child_id: int,
    observation_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    loaded = _load_care(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, role = loaded
    row = _row(db, child.id, observation_id)
    if row is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Observation not found", "observation_not_found")
    payload = observation_dict(row)
    payload["permissions"] = {"can_edit": can_edit_care(role)}
    return payload


@router.post("", status_code=status.HTTP_201_CREATED, response_model=None)
def create_observation(
    child_id: int,
    data: ObservationCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    loaded = _editor(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, _role = loaded
    period = _period_start(data.kind, data.period_start)
    if isinstance(period, JSONResponse):
        return period
    existing = (
        db.query(CareObservation)
        .filter(
            CareObservation.child_id == child.id,
            CareObservation.kind == data.kind,
            CareObservation.period_start == period,
        )
        .first()
    )
    if existing is not None:
        return error_response(
            status.HTTP_409_CONFLICT,
            "A log already exists for this day or week. Edit that log instead.",
            "observation_exists",
        )
    user: Any = current_user
    row = CareObservation(
        child_id=child.id,
        kind=data.kind,
        period_start=period,
        mood=data.mood,
        sleep=data.sleep,
        communication=data.communication,
        meals=data.meals,
        behaviour=data.behaviour,
        note=(data.note or "").strip(),
        author_id=user.id,
        author_name=_author_name(user),
    )
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return error_response(
            status.HTTP_409_CONFLICT,
            "A log already exists for this day or week. Edit that log instead.",
            "observation_exists",
        )
    except Exception:
        return _save_failed(db)
    db.refresh(row)
    child_name = (child.name or "").split()[0] if child.name else "your child"
    safe_notify(
        notify_circle,
        db,
        child,
        skip_id=user.id,
        category="care",
        kind="observation",
        title="New observation",
        body=f"{row.author_name or 'Someone'} logged how {child_name} is doing.",
        href=f"/(tabs)/care/observations/{row.id}",
        actor_id=user.id,
        data={"observation_id": row.id},
    )
    return JSONResponse(observation_dict(row), status_code=status.HTTP_201_CREATED)


@router.patch("/{observation_id}", response_model=None)
def update_observation(
    child_id: int,
    observation_id: int,
    data: ObservationUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    loaded = _editor(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, _role = loaded
    row = _row(db, child.id, observation_id)
    if row is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Observation not found", "observation_not_found")
    changes = data.model_dump(exclude_unset=True)
    if not changes:
        return error_response(status.HTTP_400_BAD_REQUEST, "Nothing to change", "nothing_to_change")
    for field, value in changes.items():
        setattr(row, field, value.strip() if isinstance(value, str) else value)
    row.updated_at = _now()
    try:
        db.commit()
    except Exception:
        return _save_failed(db)
    db.refresh(row)
    return observation_dict(row)


@router.delete("/{observation_id}", response_model=None)
def delete_observation(
    child_id: int,
    observation_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    loaded = _editor(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, _role = loaded
    row = _row(db, child.id, observation_id)
    if row is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Observation not found", "observation_not_found")
    db.delete(row)
    try:
        db.commit()
    except Exception:
        return _save_failed(db)
    return {"detail": "Observation deleted", "id": observation_id}
