"""Today, the week, marking things done, item history and summaries
(screens 31, 64, s026-s028, s092-s095, s056, s078).

An item is on a date when its on_date is that date, or it has no on_date and the
date's weekday is in its days. Paused items are left out. Marks live in
occurrences (one per item per date; marking again changes it).

Scheduled lessons are included as LESSON rows. Their ids are negative schedule
ids so they never collide with day_items.

Child mode may read the active child's day and mark one of its items DONE
(no notes, no skipping). Everything else here is for grown-ups.
"""
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from db.models import Child, CoinLedger, CoinRequest, DayItem, Note, Occurrence, Routine, ScheduleSkillChild, User, get_db
from routers.child import access_level, require_verified
from routers.coins import child_mode_of, pending_for_day
from routers.notes import MANAGERS, note_dict
from routers.routine import day_item_dict
from schemas.occurrences import OccurrenceUpsert
from schemas.routine import DAYS
from utils.auth import get_current_user
from utils.coins import iso, jar_dict, prefs_for
from utils.errors import error_response, rate_limited_response
from utils.member_permissions import member_has_permission
from utils.rate_limit import hit

LEARNING_TIMES = {
    "MORNING": "08:00",
    "AFTER_DINNER": "18:00",
    "BEDTIME": "20:00",
}

router = APIRouter(prefix="/api/routine")


def occurrence_dict(row: Any) -> Dict[str, Any]:
    return {
        "id": row.id,
        "day_item_id": row.day_item_id,
        "child_id": row.child_id,
        "routine_id": row.routine_id,
        "on_date": iso(row.on_date),
        "state": row.state,
        "help": row.help,
        "note": row.note,
        "win": bool(row.win),
        "by_user": row.by_user,
        "created_at": iso(row.created_at),
        "updated_at": iso(row.updated_at),
    }


def _child_and_access(db: Session, user: Any, child_id: int) -> tuple:
    child: Any = db.query(Child).filter(Child.id == child_id).first()
    if child is None:
        return None, None
    access = access_level(db, user, child)
    if access is None or not member_has_permission(db, user, child, "day"):
        return child, None
    return child, access


def _today(tz: Optional[str]) -> Optional[date]:
    try:
        return datetime.now(ZoneInfo(tz or "UTC")).date()
    except (ZoneInfoNotFoundError, ValueError):
        return None


def on_day(item: Any, day: date) -> bool:
    if item.paused:
        return False
    if item.on_date:
        return bool(item.on_date == day)
    return DAYS[day.weekday()] in (item.days or [])


def _plan(db: Session, child_id: int, start: date, days: int) -> tuple:
    items: Any = db.query(DayItem).filter(DayItem.child_id == child_id).all()
    lessons: Any = db.query(ScheduleSkillChild).filter(ScheduleSkillChild.child_id == child_id).all()
    window: Any = [
        Occurrence.child_id == child_id, Occurrence.on_date >= start, Occurrence.on_date < start + timedelta(days=days)
    ]
    marks: Any = db.query(Occurrence).filter(*window).all()
    return items, marks, lessons


def _lesson_on_day(item: Any, day: date) -> bool:
    days = item.days or []
    if not days:
        return True
    return DAYS[day.weekday()] in days


def _lesson_dict(item: Any, child_id: int, tz: Optional[str]) -> Dict[str, Any]:
    slot = item.time_of_day.name if item.time_of_day is not None else "MORNING"
    title = item.skill.title if item.skill is not None and item.skill.title else "Lesson"
    return {
        "id": -int(item.id),
        "child_id": child_id,
        "kind": "LESSON",
        "title": title,
        "icon": "play",
        "detail": None,
        "routine_id": None,
        "skill_id": item.skill_id,
        "days": item.days or [],
        "on_date": None,
        "time_local": LEARNING_TIMES.get(slot, "08:00"),
        "timezone": tz or "UTC",
        "remind": True,
        "remind_before_min": None,
        "location": None,
        "with_name": None,
        "notes": None,
        "who": [],
        "paused": False,
    }


def _day_body(
    items: List[Any],
    marks: List[Any],
    day: date,
    lessons: Optional[List[Any]] = None,
    child_id: int = 0,
    tz: Optional[str] = None,
) -> Dict[str, Any]:
    shown_items = [day_item_dict(item) for item in items if on_day(item, day)]
    shown_lessons = [
        _lesson_dict(item, child_id, tz) for item in (lessons or []) if _lesson_on_day(item, day)
    ]
    shown = sorted(shown_items + shown_lessons, key=lambda item: (item["time_local"], item["id"]))
    ids = {item["id"] for item in shown}
    day_marks = [mark for mark in marks if mark.on_date == day and mark.day_item_id in ids]
    done_ids = {mark.day_item_id for mark in day_marks}
    up_next = next((item["id"] for item in shown if item["id"] not in done_ids), None)
    return {
        "date": day.isoformat(),
        "items": shown,
        "occurrences": [occurrence_dict(mark) for mark in sorted(day_marks, key=lambda mark: mark.id)],
        "up_next_id": up_next,
    }


def _bad_tz() -> JSONResponse:
    return error_response(status.HTTP_400_BAD_REQUEST, "tz must be an IANA name such as Asia/Kolkata", "bad_timezone")


@router.get("/children/{child_id}/day", response_model=None)
def get_day(
    child_id: int,
    request: Request,
    on: Optional[date] = None,
    tz: Optional[str] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Today screen: the items for one date (default: today in tz), what is done, Up next,
    coins waiting for a yes, and the jar. Child mode gets the same minus the waiting list."""
    require_verified(current_user)
    child, access = _child_and_access(db, current_user, child_id)
    if child is None or access is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Child not found", "child_not_found")
    day = on or _today(tz)
    if day is None:
        return _bad_tz()
    items, marks, lessons = _plan(db, child.id, day, 1)
    body = _day_body(items, marks, day, lessons, child.id, tz)
    prefs = prefs_for(db, child.id)
    db.commit()
    body["child_id"] = child.id
    body["jar"] = jar_dict(prefs)
    body["pending"] = [] if child_mode_of(request) is not None else pending_for_day(db, child.id, day)
    return body


@router.get("/children/{child_id}/week", response_model=None)
def get_week(
    child_id: int,
    start: Optional[date] = None,
    tz: Optional[str] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Seven days from start (default: the Monday of this week in tz). One-off appointments sit on their own date."""
    require_verified(current_user)
    child, access = _child_and_access(db, current_user, child_id)
    if child is None or access is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Child not found", "child_not_found")
    if start is None:
        today = _today(tz)
        if today is None:
            return _bad_tz()
        start = today - timedelta(days=today.weekday())
    items, marks, lessons = _plan(db, child.id, start, 7)
    days = [_day_body(items, marks, start + timedelta(days=offset), lessons, child.id, tz) for offset in range(7)]
    return {"child_id": child.id, "start": start.isoformat(), "days": days, "empty": not any(d["items"] for d in days)}


@router.post("/occurrences", response_model=None)
def mark_occurrence(
    data: OccurrenceUpsert,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Done or skip for one item on one date, with how much help and a short note.
    Sending again for the same item and date changes the mark. Never touches coins."""
    require_verified(current_user)
    item: Any = db.query(DayItem).filter(DayItem.id == data.day_item_id).first()
    access = None
    if item is not None and item.child_id == data.child_id:
        _, access = _child_and_access(db, current_user, item.child_id)
    if access is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Day item not found", "day_item_not_found")
    if child_mode_of(request) is not None and (data.state != "DONE" or data.note):
        return error_response(status.HTTP_403_FORBIDDEN, "Child mode can only mark it done.", "child_mode")
    if not on_day(item, data.on_date):
        return error_response(status.HTTP_400_BAD_REQUEST, "That item isn't on that day.", "not_on_this_day")
    limit = hit(db, f"occurrence:user:{current_user.id}", 240, 3600)
    if not limit.allowed:
        return rate_limited_response(limit.retry_after)
    values = {"state": data.state, "help": data.help, "note": (data.note or "").strip() or None, "win": data.win,
              "by_user": current_user.id}
    row: Any = db.query(Occurrence).filter(Occurrence.day_item_id == item.id, Occurrence.on_date == data.on_date).first()
    created = row is None
    if created:
        row = Occurrence(day_item_id=item.id, child_id=item.child_id, routine_id=item.routine_id, on_date=data.on_date, **values)
        db.add(row)
    else:
        for field, value in values.items():
            setattr(row, field, value)
        row.updated_at = datetime.now()
    try:
        db.commit()
    except IntegrityError:
        # Two taps at once: the other one won, so update that row.
        db.rollback()
        row = db.query(Occurrence).filter(Occurrence.day_item_id == item.id, Occurrence.on_date == data.on_date).one()
        for field, value in values.items():
            setattr(row, field, value)
        db.commit()
        created = False
    db.refresh(row)
    return JSONResponse(occurrence_dict(row), status_code=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


@router.delete("/occurrences/{occurrence_id}", response_model=None)
def clear_occurrence(occurrence_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Undo a done or skip tap. Coins already given stay in the jar."""
    require_verified(current_user)
    row: Any = db.query(Occurrence).filter(Occurrence.id == occurrence_id).first()
    _, access = _child_and_access(db, current_user, row.child_id) if row is not None else (None, None)
    if row is None or access is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Mark not found", "occurrence_not_found")
    db.delete(row)
    db.commit()
    return {"detail": "Mark removed", "id": occurrence_id}


@router.get("/day-items/{item_id}/history", response_model=None)
def item_history(
    item_id: int, limit: int = 10, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    """'Last time, Monday: ...' on the item sheet: recent marks and notes for this item, newest first."""
    require_verified(current_user)
    item: Any = db.query(DayItem).filter(DayItem.id == item_id).first()
    _, access = _child_and_access(db, current_user, item.child_id) if item is not None else (None, None)
    if item is None or access is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Day item not found", "day_item_not_found")
    limit = max(1, min(limit, 50))
    marks: Any = db.query(Occurrence).filter(Occurrence.day_item_id == item.id).order_by(
        Occurrence.on_date.desc(), Occurrence.id.desc()
    ).limit(limit).all()
    notes: Any = db.query(Note).filter(Note.day_item_id == item.id).order_by(Note.created_at.desc(), Note.id.desc()).all()
    visible = [n for n in notes if access in MANAGERS or n.visible_to_family or n.author_id == current_user.id][:limit]
    last_done = next((m for m in marks if m.state == "DONE"), None)
    return {
        "item": day_item_dict(item),
        "occurrences": [occurrence_dict(m) for m in marks],
        "notes": [note_dict(db, n) for n in visible],
        "last_done": occurrence_dict(last_done) if last_done is not None else None,
    }


def _range(kind: str, day: date) -> tuple:
    if kind == "day":
        return day, day + timedelta(days=1)
    start = day - timedelta(days=day.weekday())
    return start, start + timedelta(days=7)


@router.get("/children/{child_id}/summary", response_model=None)
def summary(
    child_id: int,
    range_kind: str = "week",
    on: Optional[date] = None,
    tz: Optional[str] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """This week (range_kind=week, Monday to Sunday) or Tonight's recap (range_kind=day).
    Counts done items and how much help they took, per routine; flags the first time a
    routine was done on his own; coins earned; and the moments (wins). No streaks, no misses."""
    require_verified(current_user)
    child, access = _child_and_access(db, current_user, child_id)
    if child is None or access is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Child not found", "child_not_found")
    if range_kind not in ("day", "week"):
        return error_response(status.HTTP_400_BAD_REQUEST, "range_kind must be day or week", "bad_range")
    day = on or _today(tz)
    if day is None:
        return _bad_tz()
    start, end = _range(range_kind, day)
    span = end - start
    marks: Any = db.query(Occurrence).filter(
        Occurrence.child_id == child.id, Occurrence.on_date >= start - span, Occurrence.on_date < end
    ).all()
    now_marks = [m for m in marks if m.on_date >= start]
    before_marks = [m for m in marks if m.on_date < start]
    done = [m for m in now_marks if m.state == "DONE"]

    def count(rows: List[Any], help_kind: str) -> int:
        return sum(1 for m in rows if m.state == "DONE" and m.help == help_kind)

    routines: Any = db.query(Routine).filter(Routine.child_id == child.id).order_by(Routine.id).all()
    per_routine = []
    for routine in routines:
        rows = [m for m in done if m.routine_id == routine.id]
        first_self: Any = db.query(Occurrence).filter(
            Occurrence.routine_id == routine.id, Occurrence.state == "DONE", Occurrence.help == "HIMSELF"
        ).order_by(Occurrence.on_date, Occurrence.id).first()
        first_in_range = first_self is not None and start <= first_self.on_date < end
        per_routine.append({
            "routine_id": routine.id,
            "name": routine.name,
            "pic": routine.pic,
            "times_done": len(rows),
            "days_lit": sorted({m.on_date.isoformat() for m in rows}),
            "on_his_own": count(rows, "HIMSELF"),
            "first_time_on_his_own": first_in_range,
            "first_time_on_his_own_date": iso(first_self.on_date) if first_in_range else None,
        })
    request_rows: Any = db.query(CoinRequest.id).filter(
        CoinRequest.child_id == child.id, CoinRequest.on_date >= start, CoinRequest.on_date < end
    ).all()
    request_ids = [row.id for row in request_rows]
    earned = 0
    if request_ids:
        earn_rows: Any = db.query(CoinLedger).filter(
            CoinLedger.kind == "EARN_ROUTINE", CoinLedger.ref_id.in_(request_ids)
        ).all()
        earned = sum(int(row.delta) for row in earn_rows)
    win_notes: Any = db.query(Note).filter(Note.child_id == child.id, Note.kind == "win").all()
    moments = []
    for note in win_notes:
        when = note.happened_on or note.created_at.date()
        if start <= when < end and (access in MANAGERS or note.visible_to_family or note.author_id == current_user.id):
            moments.append({"type": "note", "date": when.isoformat(), "text": note.body, "note_id": note.id})
    for mark in done:
        if mark.win:
            moments.append({"type": "mark", "date": mark.on_date.isoformat(), "text": mark.note, "day_item_id": mark.day_item_id})
    moments.sort(key=lambda m: m["date"], reverse=True)
    return {
        "child_id": child.id,
        "range_kind": range_kind,
        "start": start.isoformat(),
        "end": (end - timedelta(days=1)).isoformat(),
        "totals": {
            "done": len(done),
            "on_his_own": count(now_marks, "HIMSELF"),
            "little_help": count(now_marks, "LITTLE_HELP"),
            "together": count(now_marks, "TOGETHER"),
        },
        "on_his_own_before": count(before_marks, "HIMSELF"),
        "more_on_his_own": count(now_marks, "HIMSELF") > count(before_marks, "HIMSELF"),
        "routines": per_routine,
        "coins_earned": earned,
        "moments": moments,
    }
