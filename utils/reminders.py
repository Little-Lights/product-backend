"""The reminder job: find reminders that are due and push them once.

Run it every few minutes from a scheduler (scripts/send_reminders.py, or
POST /api/push/reminders/run with the X-Job-Token header). Each run looks back
LOOKBACK_MINUTES, so a late or missed run still sends; the reminder_sends
unique key (item, person, due time) makes sure nothing is sent twice.
Times are stored as the family's local time plus its IANA timezone and turned
into UTC here.
"""
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from db.models import Child, DayItem, PushToken, ReminderSend, User
from routers.child import access_level
from schemas.routine import DAYS
from utils import push_notification

LOOKBACK_MINUTES = 30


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
    return {"title": title, "body": body, "sound": "default", "data": {"day_item_id": item.id, "kind": item.kind}}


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
                tokens: Any = db.query(PushToken).filter(
                    PushToken.user_id == user.id, PushToken.disabled_at == None  # noqa: E711
                ).all()
                if not tokens:
                    summary["no_device"] += 1
                    continue
                message = _message(item, child.name if child else None)
                try:
                    tickets = push_notification.send_expo_push([{"to": token.token, **message} for token in tokens])
                except Exception:
                    # Keep the claim: a reminder that arrives late is worse than one that is missed.
                    summary["failed"] += 1
                    continue
                ok = 0
                for token, ticket in zip(tokens, tickets, strict=False):
                    if ticket.get("status") == "ok":
                        ok += 1
                    elif (ticket.get("details") or {}).get("error") == "DeviceNotRegistered":
                        token.disabled_at = datetime.now()
                        summary["tokens_disabled"] += 1
                claim.tokens_sent = ok
                db.commit()
                if ok:
                    summary["sent"] += 1
    return summary
