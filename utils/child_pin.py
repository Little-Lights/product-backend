"""Grown-up PIN for leaving child mode.

The PIN belongs to the family (the profile that owns the children), so every
grown-up who can see the child unlocks with the same PIN. It is stored as a
bcrypt hash of an HMAC of the PIN with the server pepper, so a copy of the
database alone is not enough to try all 10,000 PINs.

Wrong tries and waits live in the rate_limits table, so they survive a restart.
"""
import hashlib
import hmac
import re
from datetime import datetime, timedelta
from typing import Any, Optional, Tuple

from fastapi import Request
from sqlalchemy.orm import Session

from db.models import Child, ChildModePin, RateLimit, pwd_context
from utils.settings import otp_pepper

PIN_RE = re.compile(r"^[0-9]{4}$")
PIN_TRIES = 5
FIRST_WAIT_SECONDS = 30  # screen 39 shows "try again in 0:28"
MAX_WAIT_SECONDS = 15 * 60
LOCKOUT_MEMORY = timedelta(hours=24)
SESSION_KEY = "child_mode"


def valid_pin(pin: Any) -> bool:
    return isinstance(pin, str) and bool(PIN_RE.match(pin))


def _peppered(profile_id: int, pin: str) -> str:
    message = f"{profile_id}:{pin}".encode("utf-8")
    return hmac.new(otp_pepper().encode("utf-8"), message, hashlib.sha256).hexdigest()


def hash_pin(profile_id: int, pin: str) -> str:
    return pwd_context.hash(_peppered(profile_id, pin))


def pin_matches(row: Any, pin: str) -> bool:
    try:
        return bool(pwd_context.verify(_peppered(row.profile_id, pin), row.pin_hash))
    except (ValueError, TypeError):
        return False


def family_pin(db: Session, profile_id: int) -> Any:
    return db.query(ChildModePin).filter(ChildModePin.profile_id == profile_id).first()


def save_pin(db: Session, profile_id: int, pin: str, user_id: int) -> Any:
    row: Any = family_pin(db, profile_id)
    now = datetime.now()
    if row is None:
        row = ChildModePin(profile_id=profile_id, created_at=now)
        db.add(row)
    row.pin_hash = hash_pin(profile_id, pin)
    row.set_by = user_id
    row.updated_at = now
    return row


# ---------- wrong tries ----------

def _fail_key(profile_id: int) -> str:
    return f"child_pin:fail:{profile_id}"


def _lockouts_key(profile_id: int) -> str:
    return f"child_pin:lockouts:{profile_id}"


def _row(db: Session, key: str) -> Any:
    row: Any = db.query(RateLimit).filter(RateLimit.key == key).with_for_update().first()
    if row is None:
        row = RateLimit(key=key, window_start=datetime.now(), count=0)
        db.add(row)
        db.flush()
    return row


def _seconds(delta: timedelta) -> int:
    return max(int(delta.total_seconds() + 0.999), 1)


def locked_for(db: Session, profile_id: int) -> Tuple[int, Optional[datetime]]:
    """Seconds left on the wait, and when it ends. (0, None) when not locked."""
    row: Any = db.query(RateLimit).filter(RateLimit.key == _fail_key(profile_id)).first()
    now = datetime.now()
    if row is not None and row.locked_until is not None and row.locked_until > now:
        return _seconds(row.locked_until - now), row.locked_until
    return 0, None


def record_wrong(db: Session, profile_id: int) -> Tuple[int, int, Optional[datetime]]:
    """Count a wrong PIN. Returns (tries_left, wait_seconds, locked_until)."""
    now = datetime.now()
    fails = _row(db, _fail_key(profile_id))
    fails.count = (fails.count or 0) + 1
    if fails.count < PIN_TRIES:
        tries_left = PIN_TRIES - fails.count
        db.commit()
        return tries_left, 0, None
    lockouts = _row(db, _lockouts_key(profile_id))
    if lockouts.window_start + LOCKOUT_MEMORY <= now:
        lockouts.window_start = now
        lockouts.count = 0
    lockouts.count = (lockouts.count or 0) + 1
    # 30 s, then 60 s, 120 s ... up to 15 minutes for repeated lockouts in a day.
    wait = min(FIRST_WAIT_SECONDS * 2 ** (lockouts.count - 1), MAX_WAIT_SECONDS)
    fails.count = 0
    fails.window_start = now
    fails.locked_until = now + timedelta(seconds=wait)
    db.commit()
    return 0, wait, fails.locked_until


def clear_wrong(db: Session, profile_id: int) -> None:
    db.query(RateLimit).filter(
        RateLimit.key.in_([_fail_key(profile_id), _lockouts_key(profile_id)])
    ).delete(synchronize_session=False)


# ---------- child mode in the session cookie ----------

def active_child_mode(request: Request) -> Optional[dict]:
    value = request.session.get(SESSION_KEY)
    return value if isinstance(value, dict) else None


def start_child_mode(request: Request, child: Any) -> dict:
    value = {
        "child_id": child.id,
        "profile_id": child.profile_id,
        "started_at": datetime.now().isoformat(timespec="seconds"),
    }
    request.session[SESSION_KEY] = value
    return value


def end_child_mode(request: Request) -> bool:
    return request.session.pop(SESSION_KEY, None) is not None


def child_of(db: Session, child_id: int) -> Any:
    return db.query(Child).filter(Child.id == child_id).first()
