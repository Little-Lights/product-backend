"""Star awards and adaptive levels for Learn > Games.

Stars are the user-facing name for the existing coin jar. This module only
decides how many stars an answer earns and how a child's level moves. The
jar itself is updated through utils.coins.grant_learn_game.
"""
from __future__ import annotations

import hashlib
import uuid
from datetime import date, datetime, timezone
from typing import Any, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func
from sqlalchemy.orm import Session

from db.models import AnswerEvent, CoinPrefs, LearnSettings

DAILY_CAP = 300
ANSWER_STARS = 1
ROUND_SIZE = 5
ROUND_STARS = 5
LEARN_GAME_KIND = "EARN_LEARN_GAME"
LEARN_ROUND_KIND = "EARN_LEARN_ROUND"
# Fixed namespace so a retry of the same client_event_id always maps to the same ledger ref_id.
EVENT_REF_NAMESPACE = uuid.UUID("8f3c1a90-6b2e-4d71-9c54-2e7a0b1d8f46")
DEFAULT_TIMEZONE = "Asia/Kolkata"


def valid_timezone(name: Optional[str]) -> Optional[str]:
    if not name or not isinstance(name, str):
        return None
    value = name.strip()
    if not value or len(value) > 64:
        return None
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError, KeyError):
        return None
    return value


def resolved_timezone(tz_name: Optional[str]) -> str:
    return valid_timezone(tz_name) or DEFAULT_TIMEZONE


def as_utc(stamp: datetime) -> datetime:
    """Treat naive datetimes as UTC and convert aware values to UTC."""
    if stamp.tzinfo is None:
        return stamp.replace(tzinfo=timezone.utc)
    return stamp.astimezone(timezone.utc)


def naive_utc(stamp: datetime) -> datetime:
    return as_utc(stamp).replace(tzinfo=None)


def local_today(tz_name: Optional[str]) -> date:
    zone = resolved_timezone(tz_name)
    return datetime.now(ZoneInfo(zone)).date()


def stamp_local_date(stamp: datetime, tz_name: Optional[str]) -> date:
    zone = resolved_timezone(tz_name)
    return as_utc(stamp).astimezone(ZoneInfo(zone)).date()


def event_ref_id(client_event_id: str) -> str:
    return str(uuid.uuid5(EVENT_REF_NAMESPACE, client_event_id))


def ledger_subject(game_slug: Optional[str], lesson_id: Optional[int]) -> str:
    if lesson_id is not None:
        return f"lesson:{lesson_id}"[:40]
    slug = game_slug or ""
    if len(slug) <= 40:
        return slug
    return hashlib.sha256(slug.encode("utf-8")).hexdigest()[:40]


def coin_balance(db: Session, child_id: int) -> int:
    prefs: Any = db.query(CoinPrefs).filter(CoinPrefs.child_id == child_id).first()
    if prefs is None:
        return 0
    return int(prefs.coins or 0)


def stars_earned_on(db: Session, child_id: int, day: date) -> int:
    total = db.query(func.coalesce(func.sum(AnswerEvent.stars), 0)).filter(
        AnswerEvent.child_id == child_id,
        AnswerEvent.local_date == day,
    ).scalar()
    return int(total or 0)


def stars_today_dict(db: Session, child_id: int, day: date) -> dict:
    return {
        "earned": stars_earned_on(db, child_id, day),
        "cap": DAILY_CAP,
        "balance": coin_balance(db, child_id),
    }


def remaining_cap(earned: int) -> int:
    return max(0, DAILY_CAP - int(earned or 0))


def award_within_cap(wanted: int, remaining: int) -> int:
    if wanted < 1 or remaining < 1:
        return 0
    return min(wanted, remaining)


def remember_timezone(db: Session, user_id: int, tz_name: Optional[str]) -> Optional[str]:
    zone = valid_timezone(tz_name)
    if zone is None:
        return None
    row: Any = db.query(LearnSettings).filter(LearnSettings.user_id == user_id).first()
    now = datetime.now()
    if row is None:
        row = LearnSettings(user_id=user_id, default_play_minutes=15, timezone=zone, updated_at=now)
        db.add(row)
    elif row.timezone != zone:
        row.timezone = zone
        row.updated_at = now
    return zone


def settings_timezone(db: Session, user_id: int) -> Optional[str]:
    row: Any = db.query(LearnSettings).filter(LearnSettings.user_id == user_id).first()
    if row is None:
        return None
    return valid_timezone(row.timezone)


def resolve_timezone(
    db: Session,
    user_id: int,
    query_tz: Optional[str] = None,
    session_tz: Optional[str] = None,
) -> Optional[str]:
    """Session tz, then saved learn_settings, then a valid query tz. Invalid query values are ignored."""
    remembered = remember_timezone(db, user_id, query_tz) if query_tz else None
    return valid_timezone(session_tz) or settings_timezone(db, user_id) or remembered


def progress_dict(progress: Any) -> dict:
    if progress is None:
        return {"current_stop": 1, "current_level": 1, "completed_stops": []}
    completed = progress.completed_stops or []
    return {
        "current_stop": int(progress.current_stop or 1),
        "current_level": int(progress.current_level or 1),
        "completed_stops": [int(value) for value in completed],
    }


def lesson_progress_dict() -> dict:
    return {"current_stop": 0, "current_level": 0, "completed_stops": []}


def apply_adaptive(
    progress: Any, last_level: int, total_stops: int, correct: bool, *, round_complete=None,
) -> tuple:
    """Move the child's level after one new answer. Returns (level_changed, stop_opened)."""
    level_changed = None
    stop_opened = None
    last_level = max(1, int(last_level or 1))
    total_stops = max(1, int(total_stops or 1))
    if round_complete is not None and not (correct and round_complete):
        return None, None
    if correct:
        progress.wrong_streak = 0
        progress.correct_streak = int(progress.correct_streak or 0) + 1
        if round_complete or progress.correct_streak >= 3:
            current_level = int(progress.current_level or 1)
            current_stop = int(progress.current_stop or 1)
            if current_level < last_level:
                progress.current_level = current_level + 1
                level_changed = "up"
            else:
                completed = [int(value) for value in (progress.completed_stops or [])]
                if current_stop not in completed:
                    completed.append(current_stop)
                    completed.sort()
                progress.completed_stops = completed
                if current_stop < total_stops:
                    progress.current_stop = current_stop + 1
                    progress.current_level = 1
                    stop_opened = progress.current_stop
                    level_changed = "up"
                else:
                    progress.current_level = last_level
                    level_changed = None
            progress.correct_streak = 0
            progress.wrong_streak = 0
    else:
        progress.correct_streak = 0
        progress.wrong_streak = int(progress.wrong_streak or 0) + 1
        if progress.wrong_streak >= 2:
            current_level = int(progress.current_level or 1)
            if current_level > 1:
                progress.current_level = current_level - 1
                level_changed = "down"
            progress.correct_streak = 0
            progress.wrong_streak = 0
    return level_changed, stop_opened


def how_doing(answers: list) -> str:
    if not answers:
        return "Just starting"
    recent = answers[-10:]
    if len(recent) < 3:
        return "Just starting"
    correct = sum(1 for row in recent if row.correct)
    hints = sum(1 for row in recent if row.used_hint)
    ratio = correct / len(recent)
    if ratio >= 0.7:
        if hints:
            return "Mostly right, sometimes needs a hint"
        return "Mostly right"
    if ratio >= 0.4:
        return "Getting there, needs a few tries"
    return "Needs a few tries"
