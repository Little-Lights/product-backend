"""Play sessions for Learn > Games and lesson play that uses the same star rules."""
import uuid
from datetime import date, datetime
from typing import Any, Optional

from fastapi import APIRouter, Depends, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from db.models import (
    AnswerEvent,
    Child,
    ChildGameProgress,
    LearnGame,
    PlaySession,
    Skill,
    User,
    get_db,
)
from routers.child import require_access, require_verified
from schemas.games_catalog import PlaySessionEnd, PlaySessionEvents, PlaySessionStart
from utils.auth import get_current_user
from utils.coins import grant_learn_game, prefs_for
from utils.errors import error_response
from utils.learn_game_live import PlayStop, stops_for_play
from utils.stars import (
    ANSWER_STARS,
    LEARN_GAME_KIND,
    LEARN_ROUND_KIND,
    ROUND_SIZE,
    ROUND_STARS,
    apply_adaptive,
    as_utc,
    award_within_cap,
    coin_balance,
    event_ref_id,
    ledger_subject,
    lesson_progress_dict,
    local_today,
    naive_utc,
    progress_dict,
    remaining_cap,
    resolve_timezone,
    stamp_local_date,
    stars_earned_on,
    stars_today_dict,
    valid_timezone,
)

router = APIRouter(prefix="/api/play-sessions")


def _child(db: Session, user: Any, child_id: int) -> Any:
    child: Any = db.query(Child).filter(Child.id == child_id).first()
    if child is None:
        return None
    require_access(db, user, child)
    return child


def _no_child():
    return error_response(status.HTTP_404_NOT_FOUND, "Child not found", "child_not_found")


def _session_for(db: Session, user: Any, session_id: str) -> tuple:
    session: Any = db.query(PlaySession).filter(PlaySession.id == session_id).first()
    if session is None:
        return None, None, error_response(status.HTTP_404_NOT_FOUND, "Play session not found", "session_not_found")
    child = _child(db, user, session.child_id)
    if child is None:
        return None, None, _no_child()
    return session, child, None


def _progress_row(db: Session, child_id: int, game_slug: str) -> Any:
    return (
        db.query(ChildGameProgress)
        .filter(ChildGameProgress.child_id == child_id, ChildGameProgress.game_slug == game_slug)
        .first()
    )


def _progress_for(db: Session, child_id: int, game_slug: str) -> Any:
    row: Any = _progress_row(db, child_id, game_slug)
    if row is None:
        row = ChildGameProgress(
            child_id=child_id,
            game_slug=game_slug,
            current_stop=1,
            current_level=1,
            correct_streak=0,
            wrong_streak=0,
            completed_stops=[],
        )
        db.add(row)
        db.flush()
    if row.completed_stops is None:
        row.completed_stops = []
    return row


def _stops(db: Session, game_slug: str, owner_user_id: Optional[int] = None) -> list:
    return [PlayStop(row) for row in stops_for_play(db, game_slug, owner_user_id)]


def _stop_levels(stops: list, stop_index: int) -> int:
    for stop in stops:
        if stop.stop_index == stop_index:
            return int(stop.levels or 3)
    return 3


def _naive(value: datetime) -> datetime:
    return naive_utc(value)


def _lock_session(db: Session, session_id: str) -> Any:
    query = db.query(PlaySession).filter(PlaySession.id == session_id)
    bind = db.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        query = query.with_for_update()
    return query.first()


@router.post("", status_code=status.HTTP_201_CREATED, response_model=None)
@router.post("/", status_code=status.HTTP_201_CREATED, response_model=None)
def start_session(
    data: PlaySessionStart,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    child = _child(db, current_user, data.child_id)
    if child is None:
        return _no_child()
    game = None
    lesson = None
    if data.game_slug:
        game = db.query(LearnGame).filter(LearnGame.slug == data.game_slug).first()
        if game is None or game.status == "hidden":
            return error_response(status.HTTP_404_NOT_FOUND, "Game not found", "game_not_found")
        if game.status == "coming_soon":
            return error_response(status.HTTP_409_CONFLICT, "This game is not live yet.", "game_not_live")
    else:
        lesson = db.query(Skill).filter(Skill.id == data.lesson_id).first()
        if lesson is None:
            return error_response(status.HTTP_404_NOT_FOUND, "Lesson not found", "lesson_not_found")
    zone = valid_timezone(data.tz)
    if zone:
        resolve_timezone(db, int(current_user.id), query_tz=zone)
    prefs_for(db, child.id, lock=True)
    start_stop = None
    if game is not None:
        progress = _progress_row(db, child.id, str(game.slug))
        start_stop = int(progress.current_stop or 1) if progress is not None else 1
    now = naive_utc(datetime.now().astimezone())
    session = PlaySession(
        id=str(uuid.uuid4()),
        child_id=child.id,
        started_by=current_user.id,
        game_slug=game.slug if game is not None else None,
        lesson_id=lesson.id if lesson is not None else None,
        mode=data.mode,
        planned_minutes=data.planned_minutes,
        tz=zone or resolve_timezone(db, int(current_user.id)),
        started_at=now,
        stars_earned=0,
        answers_correct=0,
        answers_total=0,
        round_progress=0,
        start_stop=start_stop,
        end_stop=None,
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    return {"session_id": session.id, "started_at": session.started_at.isoformat()}


def _process_events(db: Session, current_user: Any, session_id: str, data: PlaySessionEvents):
    session, child, error = _session_for(db, current_user, session_id)
    if error is not None:
        return error
    prefs_for(db, child.id, lock=True)
    session = _lock_session(db, session_id)
    if session.ended_at is not None:
        db.rollback()
        return error_response(status.HTTP_409_CONFLICT, "This play session has already ended.", "session_ended")
    zone = resolve_timezone(db, int(current_user.id), session_tz=session.tz)
    today = local_today(zone)
    remaining_by_day: dict[date, int] = {}
    awarded = 0
    level_changed = None
    stop_opened = None
    progress = None
    stops = []
    if session.game_slug:
        stops = _stops(db, session.game_slug, int(current_user.id))
    seen_in_batch = set()
    subject = ledger_subject(session.game_slug, session.lesson_id)

    def remaining_for(day: date) -> int:
        if day not in remaining_by_day:
            remaining_by_day[day] = remaining_cap(stars_earned_on(db, child.id, day))
        return remaining_by_day[day]

    for item in data.events:
        if item.client_event_id in seen_in_batch:
            continue
        seen_in_batch.add(item.client_event_id)
        existing: Any = db.query(AnswerEvent).filter(AnswerEvent.client_event_id == item.client_event_id).first()
        if existing is not None:
            if existing.child_id != child.id or existing.session_id != session.id:
                db.rollback()
                return error_response(
                    status.HTTP_409_CONFLICT,
                    "That id was already used for something else.",
                    "idempotency_conflict",
                )
            continue
        event_day = stamp_local_date(item.answered_at, zone)
        remaining = remaining_for(event_day)
        event_stars = 0
        ref_id = event_ref_id(item.client_event_id)
        if item.correct:
            take = award_within_cap(ANSWER_STARS, remaining)
            if take:
                _, paid = grant_learn_game(
                    db, child.id, LEARN_GAME_KIND, ref_id, subject, current_user.id, take,
                )
                event_stars += paid
                remaining -= paid
        # Older clients and lesson quizzes count attempts. New games count solved boards.
        guided = bool(session.game_slug and item.round_step is not None)
        round_size = ROUND_SIZE
        if guided:
            round_size = {"memory-garden": 1, "draw-with-pip": 3, "trace-numbers": 4}.get(
                session.game_slug, ROUND_SIZE,
            )
            if item.round_step == 1:
                session.round_progress = 0
        if not guided or item.correct:
            session.round_progress = int(session.round_progress or 0) + 1
        round_complete = int(session.round_progress or 0) >= round_size
        session.answers_total = int(session.answers_total or 0) + 1
        if item.correct:
            session.answers_correct = int(session.answers_correct or 0) + 1
        if round_complete:
            session.round_progress = 0
            take = award_within_cap(ROUND_STARS, remaining)
            if take:
                _, paid = grant_learn_game(
                    db, child.id, LEARN_ROUND_KIND, ref_id, subject, current_user.id, take,
                )
                event_stars += paid
                remaining -= paid
        remaining_by_day[event_day] = remaining
        db.add(AnswerEvent(
            session_id=session.id,
            child_id=child.id,
            client_event_id=item.client_event_id,
            question_key=item.question_key,
            stop_index=item.stop_index,
            level=item.level,
            correct=bool(item.correct),
            used_hint=bool(item.used_hint),
            answered_at=_naive(item.answered_at),
            stars=event_stars,
            local_date=event_day,
        ))
        awarded += event_stars
        session.stars_earned = int(session.stars_earned or 0) + event_stars
        if session.game_slug:
            if progress is None:
                progress = _progress_for(db, child.id, session.game_slug)
            current_stop = int(progress.current_stop or 1)
            if guided and session.game_slug != "count-with-pip":
                level = max(1, min(3, item.level))
                progress.current_level = min(3, level + int(round_complete))
                if progress.current_level > level:
                    level_changed = "up"
            elif item.stop_index == 0 or item.stop_index == current_stop:
                last_level = _stop_levels(stops, current_stop)
                if guided:
                    progress.current_level = max(1, min(last_level, item.level))
                moved, opened = apply_adaptive(
                    progress, last_level, len(stops) or 1, bool(item.correct),
                    round_complete=round_complete if guided else None,
                )
                if moved is not None:
                    level_changed = moved
                if opened is not None:
                    stop_opened = opened
            progress.last_played_at = naive_utc(datetime.now().astimezone())
    db.commit()
    db.refresh(session)
    if session.game_slug:
        progress = _progress_row(db, child.id, session.game_slug)
        body_progress = progress_dict(progress)
    else:
        body_progress = lesson_progress_dict()
        level_changed = None
        stop_opened = None
    return {
        "stars_awarded": awarded,
        "stars_today": stars_today_dict(db, child.id, today),
        "progress": body_progress,
        "level_changed": level_changed,
        "stop_opened": stop_opened,
    }


@router.post("/{session_id}/events", response_model=None)
def session_events(
    session_id: str,
    data: PlaySessionEvents,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    try:
        return _process_events(db, current_user, session_id, data)
    except IntegrityError:
        db.rollback()
        try:
            return _process_events(db, current_user, session_id, data)
        except IntegrityError:
            db.rollback()
            return error_response(
                status.HTTP_409_CONFLICT,
                "That id was already used for something else.",
                "idempotency_conflict",
            )
    except Exception:
        db.rollback()
        raise


def _end_summary(db: Session, session: Any, child: Any) -> dict:
    ended = as_utc(session.ended_at) if session.ended_at is not None else as_utc(datetime.now().astimezone())
    started = as_utc(session.started_at) if session.started_at is not None else ended
    seconds = (ended - started).total_seconds()
    minutes = max(0, int(seconds // 60))
    game_name = None
    end_stop_title = None
    start_stop = session.start_stop
    end_stop = session.end_stop
    if session.game_slug:
        game: Any = db.query(LearnGame).filter(LearnGame.slug == session.game_slug).first()
        game_name = game.name if game is not None else session.game_slug
        if end_stop is not None:
            stops = _stops(db, session.game_slug, session.started_by)
            stop = next((row for row in stops if row.stop_index == int(end_stop)), None)
            end_stop_title = stop.title if stop is not None else None
    elif session.lesson_id is not None:
        lesson: Any = db.query(Skill).filter(Skill.id == session.lesson_id).first()
        game_name = lesson.title if lesson is not None else None
        start_stop = None
        end_stop = None
        end_stop_title = None
    return {
        "game_name": game_name,
        "minutes_played": minutes,
        "stars_earned": int(session.stars_earned or 0),
        "balance": coin_balance(db, child.id),
        "start_stop": start_stop,
        "end_stop": end_stop,
        "end_stop_title": end_stop_title,
    }


@router.post("/{session_id}/end", response_model=None)
def end_session(
    session_id: str,
    data: PlaySessionEnd,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    session, child, error = _session_for(db, current_user, session_id)
    if error is not None:
        return error
    prefs_for(db, child.id, lock=True)
    session = _lock_session(db, session_id)
    if session.ended_at is None:
        session.ended_at = _naive(data.ended_at)
        session.end_reason = data.end_reason
        if session.game_slug:
            progress = _progress_row(db, child.id, session.game_slug)
            if progress is not None:
                session.end_stop = int(progress.current_stop or 1)
            else:
                session.end_stop = int(session.start_stop or 1)
        db.commit()
        db.refresh(session)
    else:
        db.commit()
    return _end_summary(db, session, child)
