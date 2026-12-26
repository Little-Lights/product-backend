"""Routines, reminders and appointments (Add sheet: Routine or reminder, Appointment).

Routine = a named list of steps (each step can have a photo).
Day item = something on the child's day at a time: a ROUTINE (points at a routine),
a REMINDER, or an APPOINTMENT (date, place, with whom, notes). Every day item keeps
its local time (HH:MM) and the IANA timezone it was set in; the reminder job turns
that into UTC.

Parents (owner/parent) add and change these. Everyone with access can read.
Child mode can only read GET /api/routine/children/{child_id} (the routine steps).
"""
from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, UploadFile, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from db.models import Child, DayItem, Routine, RoutineStep, User, get_db
from routers.child import access_level, require_access, require_editor, require_verified
from schemas.routine import DayItemCreate, DayItemUpdate, RoutineCreate, RoutineUpdate, StepIn, StepsReplace
from utils.auth import get_current_user
from utils.errors import error_response
from utils.file_handler import delete_file, get_file_url
from utils.image_upload import PhotoError, store_photo
from utils.member_permissions import require_member_permission

router = APIRouter(prefix="/api/routine")


def _iso(value: Any) -> Optional[str]:
    return value.isoformat() if value else None


def step_dict(step: Any) -> Dict[str, Any]:
    return {
        "id": step.id,
        "position": step.position,
        "text": step.text,
        "say": step.say,
        "pic": step.pic,
        "photo_url": get_file_url(step.photo_url) if step.photo_url else None,
    }


def routine_dict(routine: Any) -> Dict[str, Any]:
    return {
        "id": routine.id,
        "child_id": routine.child_id,
        "name": routine.name,
        "pic": routine.pic,
        "coins": routine.coins,
        "bonus": routine.bonus,
        "help_level": routine.help_level,
        "steps": [step_dict(step) for step in routine.steps],
        "created_by": routine.created_by,
        "created_at": _iso(routine.created_at),
        "updated_at": _iso(routine.updated_at),
    }


def day_item_dict(item: Any) -> Dict[str, Any]:
    return {
        "id": item.id,
        "child_id": item.child_id,
        "kind": item.kind,
        "title": item.title,
        "icon": item.icon,
        "detail": item.detail,
        "routine_id": item.routine_id,
        "days": item.days or [],
        "on_date": _iso(item.on_date),
        "time_local": item.time_local,
        "timezone": item.timezone,
        "remind": item.remind,
        "remind_before_min": item.remind_before_min,
        "location": item.location,
        "with_name": item.with_name,
        "notes": item.notes,
        "who": item.who or [],
        "paused": item.paused,
        "created_by": item.created_by,
        "created_at": _iso(item.created_at),
        "updated_at": _iso(item.updated_at),
    }


def _child(db: Session, child_id: int) -> Any:
    return db.query(Child).filter(Child.id == child_id).first()


def _not_found(what: str, code: str) -> JSONResponse:
    return error_response(status.HTTP_404_NOT_FOUND, f"{what} not found", code)


def _set_steps(db: Session, routine: Any, steps: List[StepIn]) -> Optional[JSONResponse]:
    """Replace the steps. A step sent with its id keeps its photo. Removed steps lose theirs."""
    old = {step.id: step for step in routine.steps}
    keep_ids = {step.id for step in steps if step.id is not None}
    if not keep_ids <= set(old):
        return error_response(status.HTTP_400_BAD_REQUEST, "A step does not belong to this routine.", "bad_step_id")
    removed_photos = []
    for step_id, step in old.items():
        if step_id not in keep_ids:
            if step.photo_url:
                removed_photos.append(step.photo_url)
            routine.steps.remove(step)
            db.delete(step)
    for position, item in enumerate(steps):
        target: Any = old[item.id] if item.id is not None else RoutineStep()
        target.position = position
        target.text = item.text.strip()
        target.say = item.say
        target.pic = item.pic
        if item.id is None:
            routine.steps.append(target)
    db.flush()
    for path in removed_photos:
        delete_file(path)
    return None


# ---------- day items (put before /{routine_id} so the paths never mix) ----------


def _check_item(db: Session, child: Any, values: Dict[str, Any]) -> Optional[JSONResponse]:
    kind = values["kind"]
    if kind == "ROUTINE":
        routine: Any = db.query(Routine).filter(Routine.id == values.get("routine_id")).first()
        if routine is None or routine.child_id != child.id:
            return _not_found("Routine", "routine_not_found")
    elif values.get("routine_id") is not None:
        return error_response(status.HTTP_400_BAD_REQUEST, "Only a routine can point at a routine.", "routine_not_allowed")
    if kind == "APPOINTMENT" and not values.get("on_date"):
        return error_response(status.HTTP_400_BAD_REQUEST, "An appointment needs a date.", "date_required")
    if kind != "APPOINTMENT" and not values.get("on_date") and not values.get("days"):
        return error_response(status.HTTP_400_BAD_REQUEST, "Pick the days, or one date.", "days_required")
    for user_id in values.get("who") or []:
        person: Any = db.query(User).filter(User.id == user_id).first()
        if person is None or not access_level(db, person, child):
            return error_response(
                status.HTTP_400_BAD_REQUEST, "Everyone picked must be in this child's family.", "who_not_in_family"
            )
    return None


@router.post("/day-items", status_code=status.HTTP_201_CREATED, response_model=None)
def create_day_item(
    data: DayItemCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Add a routine time, a reminder or an appointment. Returns the whole item."""
    require_verified(current_user)
    child = _child(db, data.child_id)
    if child is None:
        return _not_found("Child", "child_not_found")
    require_editor(db, current_user, child)
    denied = require_member_permission(db, current_user, child, "day")
    if denied is not None:
        return denied
    values = data.model_dump()
    problem = _check_item(db, child, values)
    if problem:
        return problem
    if values["remind"] and values["remind_before_min"] is None:
        values["remind_before_min"] = 0
    if values["kind"] != "APPOINTMENT":
        values["location"] = values["with_name"] = None
    item = DayItem(created_by=current_user.id, paused=False, **values)
    db.add(item)
    db.commit()
    db.refresh(item)
    return JSONResponse(day_item_dict(item), status_code=status.HTTP_201_CREATED)


@router.get("/day-items/children/{child_id}", response_model=None)
def list_day_items(
    child_id: int,
    kind: Optional[str] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Everything on this child's day, ordered by date then time. Filter by kind."""
    require_verified(current_user)
    child = _child(db, child_id)
    if child is None:
        return _not_found("Child", "child_not_found")
    require_access(db, current_user, child)
    denied = require_member_permission(db, current_user, child, "day")
    if denied is not None:
        return denied
    if kind is not None and kind not in ("ROUTINE", "REMINDER", "APPOINTMENT"):
        return error_response(status.HTTP_400_BAD_REQUEST, "kind must be ROUTINE, REMINDER or APPOINTMENT", "bad_kind")
    query = db.query(DayItem).filter(DayItem.child_id == child.id)
    if kind:
        query = query.filter(DayItem.kind == kind)
    items: Any = query.all()
    items.sort(key=lambda item: (item.on_date.isoformat() if item.on_date else "", item.time_local, item.id))
    return {"child_id": child.id, "items": [day_item_dict(item) for item in items]}


def _load_item(db: Session, user: Any, item_id: int, edit: bool) -> Any:
    item: Any = db.query(DayItem).filter(DayItem.id == item_id).first()
    if item is None:
        return None
    child = _child(db, item.child_id)
    if edit:
        require_editor(db, user, child)
    else:
        require_access(db, user, child)
    denied = require_member_permission(db, user, child, "day")
    if denied is not None:
        return denied
    return item


@router.get("/day-items/{item_id}", response_model=None)
def get_day_item(item_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_verified(current_user)
    item = _load_item(db, current_user, item_id, edit=False)
    if isinstance(item, JSONResponse):
        return item
    return day_item_dict(item) if item else _not_found("Day item", "day_item_not_found")


@router.patch("/day-items/{item_id}", response_model=None)
def update_day_item(
    item_id: int,
    data: DayItemUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Change any part of it, or pause it (paused items stay but never remind)."""
    require_verified(current_user)
    item = _load_item(db, current_user, item_id, edit=True)
    if isinstance(item, JSONResponse):
        return item
    if item is None:
        return _not_found("Day item", "day_item_not_found")
    changes = data.model_dump(exclude_unset=True)
    if not changes:
        return error_response(status.HTTP_400_BAD_REQUEST, "Nothing to change", "nothing_to_change")
    for required in ("title", "time_local", "timezone", "remind", "paused"):
        if required in changes and changes[required] is None:
            return error_response(status.HTTP_400_BAD_REQUEST, f"{required} cannot be empty", "field_required")
    merged = {**day_item_dict(item), **changes}
    merged["on_date"] = changes["on_date"] if "on_date" in changes else item.on_date
    problem = _check_item(db, _child(db, item.child_id), merged)
    if problem:
        return problem
    for field, value in changes.items():
        setattr(item, field, value)
    if item.remind and item.remind_before_min is None:
        item.remind_before_min = 0
    item.updated_at = datetime.now()
    db.commit()
    db.refresh(item)
    return day_item_dict(item)


@router.delete("/day-items/{item_id}", response_model=None)
def delete_day_item(item_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_verified(current_user)
    item = _load_item(db, current_user, item_id, edit=True)
    if isinstance(item, JSONResponse):
        return item
    if item is None:
        return _not_found("Day item", "day_item_not_found")
    db.delete(item)
    db.commit()
    return {"detail": "Removed from the day", "id": item_id}


# ---------- step photos ----------


def _load_step(db: Session, user: Any, step_id: int) -> Any:
    step: Any = db.query(RoutineStep).filter(RoutineStep.id == step_id).first()
    if step is None:
        return None
    routine: Any = db.query(Routine).filter(Routine.id == step.routine_id).first()
    child = _child(db, routine.child_id)
    require_editor(db, user, child)
    denied = require_member_permission(db, user, child, "day")
    if denied is not None:
        return denied
    return step


@router.post("/steps/{step_id}/photo", response_model=None)
async def upload_step_photo(
    step_id: int,
    photo_file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """A real photo for one step (JPEG, PNG or WebP, up to 8 MB; EXIF removed). Returns the step."""
    require_verified(current_user)
    step = _load_step(db, current_user, step_id)
    if isinstance(step, JSONResponse):
        return step
    if step is None:
        return _not_found("Step", "step_not_found")
    try:
        stored = await store_photo(photo_file)
    except PhotoError as exc:
        return error_response(exc.status_code, exc.detail, exc.code)
    old = step.photo_url
    step.photo_url = stored
    db.commit()
    db.refresh(step)
    if old:
        delete_file(old)
    return step_dict(step)


@router.delete("/steps/{step_id}/photo", response_model=None)
def remove_step_photo(step_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_verified(current_user)
    step = _load_step(db, current_user, step_id)
    if isinstance(step, JSONResponse):
        return step
    if step is None:
        return _not_found("Step", "step_not_found")
    old = step.photo_url
    step.photo_url = None
    db.commit()
    db.refresh(step)
    if old:
        delete_file(old)
    return step_dict(step)


# ---------- routines ----------


@router.post("", status_code=status.HTTP_201_CREATED, response_model=None)
def create_routine(
    data: RoutineCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Make a routine with its steps. Returns the whole routine with step ids."""
    require_verified(current_user)
    child = _child(db, data.child_id)
    if child is None:
        return _not_found("Child", "child_not_found")
    require_editor(db, current_user, child)
    denied = require_member_permission(db, current_user, child, "day")
    if denied is not None:
        return denied
    if any(step.id is not None for step in data.steps):
        return error_response(status.HTTP_400_BAD_REQUEST, "New steps cannot have an id.", "bad_step_id")
    routine: Any = Routine(
        child_id=child.id,
        name=data.name.strip(),
        pic=data.pic,
        coins=data.coins,
        bonus=data.bonus,
        help_level=data.help_level,
        created_by=current_user.id,
    )
    db.add(routine)
    db.flush()
    _set_steps(db, routine, data.steps)
    db.commit()
    db.refresh(routine)
    return JSONResponse(routine_dict(routine), status_code=status.HTTP_201_CREATED)


@router.get("/children/{child_id}", response_model=None)
def list_routines(child_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """A child's routines with their steps. Child mode may read this for the active child."""
    require_verified(current_user)
    child = _child(db, child_id)
    if child is None:
        return _not_found("Child", "child_not_found")
    require_access(db, current_user, child)
    denied = require_member_permission(db, current_user, child, "day")
    if denied is not None:
        return denied
    routines: Any = db.query(Routine).filter(Routine.child_id == child.id).order_by(Routine.id).all()
    return {"child_id": child.id, "routines": [routine_dict(routine) for routine in routines]}


def _load_routine(db: Session, user: Any, routine_id: int, edit: bool) -> Any:
    routine: Any = db.query(Routine).filter(Routine.id == routine_id).first()
    if routine is None:
        return None
    child = _child(db, routine.child_id)
    if edit:
        require_editor(db, user, child)
    else:
        require_access(db, user, child)
    denied = require_member_permission(db, user, child, "day")
    if denied is not None:
        return denied
    return routine


@router.get("/{routine_id}", response_model=None)
def get_routine(routine_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_verified(current_user)
    routine = _load_routine(db, current_user, routine_id, edit=False)
    if isinstance(routine, JSONResponse):
        return routine
    return routine_dict(routine) if routine else _not_found("Routine", "routine_not_found")


@router.patch("/{routine_id}", response_model=None)
def update_routine(
    routine_id: int,
    data: RoutineUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    routine = _load_routine(db, current_user, routine_id, edit=True)
    if isinstance(routine, JSONResponse):
        return routine
    if routine is None:
        return _not_found("Routine", "routine_not_found")
    changes = data.model_dump(exclude_unset=True)
    if not changes:
        return error_response(status.HTTP_400_BAD_REQUEST, "Nothing to change", "nothing_to_change")
    if "name" in changes and changes["name"] is None:
        return error_response(status.HTTP_400_BAD_REQUEST, "A routine needs a name.", "field_required")
    for field, value in changes.items():
        setattr(routine, field, value.strip() if isinstance(value, str) else value)
    routine.updated_at = datetime.now()
    db.commit()
    db.refresh(routine)
    return routine_dict(routine)


@router.put("/{routine_id}/steps", response_model=None)
def replace_steps(
    routine_id: int,
    data: StepsReplace,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Send the full step list in order. Steps sent with their id keep their photo."""
    require_verified(current_user)
    routine = _load_routine(db, current_user, routine_id, edit=True)
    if isinstance(routine, JSONResponse):
        return routine
    if routine is None:
        return _not_found("Routine", "routine_not_found")
    problem = _set_steps(db, routine, data.steps)
    if problem:
        db.rollback()
        return problem
    routine.updated_at = datetime.now()
    db.commit()
    db.refresh(routine)
    return routine_dict(routine)


@router.delete("/{routine_id}", response_model=None)
def delete_routine(routine_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Deletes the routine, its steps (and step photos) and the day items that use it."""
    require_verified(current_user)
    routine = _load_routine(db, current_user, routine_id, edit=True)
    if isinstance(routine, JSONResponse):
        return routine
    if routine is None:
        return _not_found("Routine", "routine_not_found")
    photos = [step.photo_url for step in routine.steps if step.photo_url]
    db.query(DayItem).filter(DayItem.routine_id == routine.id).delete(synchronize_session=False)
    db.delete(routine)
    db.commit()
    for path in photos:
        delete_file(path)
    return {"detail": "Routine deleted", "id": routine_id}
