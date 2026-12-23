"""The reminder job: find reminders that are due and push them once.

Run it every few minutes from a scheduler (scripts/send_reminders.py, or
POST /api/push/reminders/run with the X-Job-Token header). Each run looks back
LOOKBACK_MINUTES, so a late or missed run still sends; the reminder_sends
unique key (item, person, due time) makes sure nothing is sent twice.
Times are stored as the family's local time plus its IANA timezone and turned
into UTC here.

The same job also sends learning-slot reminders and medicine reminders.
"""
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from db.models import (
    CareMedicine,
    Child,
    DayItem,
    NotificationSend,
    PushToken,
    ReminderSend,
    ScheduleSkillChild,
    Skill,
    User,
)
from routers.child import access_level
from schemas.routine import DAYS
from utils.notify import circle_users, notify_user, safe_notify

LOOKBACK_MINUTES = 30
TIME_RE = re.compile(r"^([01][0-9]|2[0-3]):[0-5][0-9]$")
LEARNING_TIMES = {
    "MORNING": "08:00",
    "AFTER_DINNER": "18:00",
    "BEDTIME": "20:00",
}


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _due_utc(item: Any, on: date) -> datetime:
    hour, minute = (int(part) for part in item.time_local.split(":"))
    local = datetime(on.year, on.month, on.day, hour, minute, tzinfo=ZoneInfo(item.timezone))
    local -= timedelta(minutes=item.remind_before_min or 0)
    return local.astimezone(timezone.utc).replace(tzinfo=None)


def due_times(item: Any, start_utc: datetime, end_utc: datetime) -> List[datetime]:
    """Due times (naive UTC) of this item that fall in (start, end]."""
    if item.on_date:
        candidates = [item.on_date]
    else:
        zone = ZoneInfo(item.timezone)
        local_end = end_utc.replace(tzinfo=timezone.utc).astimezone(zone).date()
        # The reminder can be up to a week before the item, so look that far ahead.
        span = (item.remind_before_min or 0) // (24 * 60) + 2
        candidates = [local_end + timedelta(days=offset) for offset in range(-1, span)]
        candidates = [day for day in candidates if DAYS[day.weekday()] in (item.days or [])]
    found = []
    for day in candidates:
        due = _due_utc(item, day)
        if start_utc < due <= end_utc:
            found.append(due)
    return found


def _recipients(db: Session, item: Any) -> List[Any]:
    """The grown-ups in 'who', or the person who made it. Only people who can still see the child."""
    child: Any = db.query(Child).filter(Child.id == item.child_id).first()
    ids = list(item.who or []) or ([item.created_by] if item.created_by else [])
    users = db.query(User).filter(User.id.in_(ids)).all() if ids else []
    return [user for user in users if user.is_active and child is not None and access_level(db, user, child)]


def _message(item: Any, child_name: Optional[str]) -> Dict[str, Any]:
    if item.kind == "APPOINTMENT":
        when = f"at {item.time_local}"
        body = f"{item.title} {when}" + (f" at {item.location}" if item.location else "")
    else:
        body = f"{item.title} at {item.time_local}"
    title = f"For {child_name}" if child_name else "Little Lights"
    href = f"/item/{item.id}"
    return {
        "title": title,
        "body": body,
        "sound": "default",
        "data": {"day_item_id": item.id, "kind": item.kind, "category": "calendar", "href": href},
        "href": href,
    }


def _child_timezone(db: Session, child_id: int) -> str:
    item: Any = (
        db.query(DayItem.timezone)
        .filter(DayItem.child_id == child_id)
        .order_by(DayItem.id.desc())
        .first()
    )
    zone = item[0] if item and item[0] else "UTC"
    try:
        ZoneInfo(zone)
        return zone
    except Exception:
        return "UTC"


def _slot_due(time_local: str, zone_name: str, days: List[str], start_utc: datetime, end_utc: datetime) -> List[datetime]:
    if not TIME_RE.match(time_local or ""):
        return []
    zone = ZoneInfo(zone_name)
    local_end = end_utc.replace(tzinfo=timezone.utc).astimezone(zone).date()
    found = []
    hour, minute = (int(part) for part in time_local.split(":"))
    for offset in range(-1, 3):
        day = local_end + timedelta(days=offset)
        if days and DAYS[day.weekday()] not in days:
            continue
        local = datetime(day.year, day.month, day.day, hour, minute, tzinfo=zone)
        due = local.astimezone(timezone.utc).replace(tzinfo=None)
        if start_utc < due <= end_utc:
            found.append(due)
    return found


def _claim_send(db: Session, kind: str, ref_id: int, user_id: int, due: datetime) -> bool:
    claim: Any = NotificationSend(kind=kind, ref_id=ref_id, user_id=user_id, due_at_utc=due)
    db.add(claim)
    try:
        db.commit()
        return True
    except IntegrityError:
        db.rollback()
        return False


def _run_learning(db: Session, start: datetime, end: datetime, summary: Dict[str, int]) -> None:
    rows: Any = db.query(ScheduleSkillChild).all()
    for item in rows:
        child: Any = db.query(Child).filter(Child.id == item.child_id).first()
        if child is None:
            continue
        skill: Any = db.query(Skill).filter(Skill.id == item.skill_id).first()
        slot = item.time_of_day.name if item.time_of_day is not None else "MORNING"
        time_local = LEARNING_TIMES.get(slot, "08:00")
        zone = _child_timezone(db, child.id)
        title_skill = skill.title if skill else "A lesson"
        child_name = (child.name or "").split()[0] if child.name else ""
        for due in _slot_due(time_local, zone, list(item.days or []), start, end):
            for user in circle_users(db, child):
                summary["due"] += 1
                if not _claim_send(db, "learning", item.id, user.id, due):
                    summary["already_sent"] += 1
                    continue
                body = f"{title_skill} is ready" + (f" for {child_name}" if child_name else "")
                safe_notify(
                    notify_user,
                    db,
                    user.id,
                    category="learning",
                    kind="learning_reminder",
                    title="Lesson reminder",
                    body=body,
                    href=f"/learn/lesson/{item.skill_id}",
                    child_id=child.id,
                    data={"skill_id": item.skill_id, "schedule_id": item.id},
                )
                tokens: Any = db.query(PushToken).filter(
                    PushToken.user_id == user.id, PushToken.disabled_at == None  # noqa: E711
                ).all()
                if tokens:
                    summary["sent"] += 1
                else:
                    summary["no_device"] += 1


def _medicine_time(value: Optional[str]) -> Optional[str]:
    raw = (value or "").strip()
    if TIME_RE.match(raw):
        return raw
    match = re.search(r"([01]?\d|2[0-3]):([0-5]\d)", raw)
    if not match:
        return None
    return f"{int(match.group(1)):02d}:{match.group(2)}"


def _run_medicines(db: Session, start: datetime, end: datetime, summary: Dict[str, int]) -> None:
    rows: Any = db.query(CareMedicine).filter(
        CareMedicine.archived == False, CareMedicine.notify_parents == True  # noqa: E712
    ).all()
    for medicine in rows:
        time_local = _medicine_time(medicine.scheduled_time)
        if not time_local:
            continue
        child: Any = db.query(Child).filter(Child.id == medicine.child_id).first()
        if child is None:
            continue
        zone = _child_timezone(db, child.id)
        child_name = (child.name or "").split()[0] if child.name else ""
        days = list(DAYS)
        for due in _slot_due(time_local, zone, days, start, end):
            for user in circle_users(db, child):
                summary["due"] += 1
                if not _claim_send(db, "medicine", medicine.id, user.id, due):
                    summary["already_sent"] += 1
                    continue
                body = f"{medicine.name} {medicine.dose} at {time_local}"
                if child_name:
                    body = f"{child_name}: {body}"
                safe_notify(
                    notify_user,
                    db,
                    user.id,
                    category="care",
                    kind="medicine_reminder",
                    title="Medicine reminder",
                    body=body,
                    href="/(tabs)/care/medicines",
                    child_id=child.id,
                    data={"medicine_id": medicine.id},
                )
                tokens: Any = db.query(PushToken).filter(
                    PushToken.user_id == user.id, PushToken.disabled_at == None  # noqa: E711
                ).all()
                if tokens:
                    summary["sent"] += 1
                else:
                    summary["no_device"] += 1


def run_reminders(db: Session, now_utc: Optional[datetime] = None) -> Dict[str, int]:
    """Send every reminder due in the last LOOKBACK_MINUTES that hasn't been sent. Safe to run often."""
    end = now_utc or utc_now()
    start = end - timedelta(minutes=LOOKBACK_MINUTES)
    summary = {"due": 0, "sent": 0, "already_sent": 0, "no_device": 0, "tokens_disabled": 0, "failed": 0}
    items = db.query(DayItem).filter(DayItem.remind == True, DayItem.paused == False).all()  # noqa: E712
    for item in items:
        for due in due_times(item, start, end):
            child: Any = db.query(Child).filter(Child.id == item.child_id).first()
            for user in _recipients(db, item):
                summary["due"] += 1
                # Claim this send first. If another run already claimed it, skip.
                claim: Any = ReminderSend(day_item_id=item.id, user_id=user.id, due_at_utc=due, tokens_sent=0)
                db.add(claim)
                try:
                    db.commit()
                except IntegrityError:
                    db.rollback()
                    summary["already_sent"] += 1
                    continue
                message = _message(item, child.name if child else None)
                safe_notify(
                    notify_user,
                    db,
                    user.id,
                    category="calendar",
                    kind="calendar_reminder",
                    title=message["title"],
                    body=message["body"],
                    href=message["href"],
                    child_id=item.child_id,
                    data={"day_item_id": item.id, "kind": item.kind},
                )
                tokens: Any = db.query(PushToken).filter(
                    PushToken.user_id == user.id, PushToken.disabled_at == None  # noqa: E711
                ).all()
                if not tokens:
                    summary["no_device"] += 1
                    continue
                claim.tokens_sent = len(tokens)
                db.commit()
                summary["sent"] += 1
    _run_learning(db, start, end, summary)
    _run_medicines(db, start, end, summary)
    return summary
