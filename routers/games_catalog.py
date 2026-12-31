"""Learn > Games catalog, game detail, path progress and stars today.

These routes sit under /api/games and /api/children. The older lesson quiz
stays under /api/game (singular) and is not changed here.
"""
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from db.models import (
    AnswerEvent,
    Child,
    ChildGameProgress,
    GameTopic,
    LearnGame,
    LearnGamePack,
    PlaySession,
    User,
    get_db,
)
from routers.child import require_access, require_verified
from utils.auth import get_current_user
from utils.errors import error_response
from utils.learn_game_live import packs_for_play, stops_for_play
from utils.stars import (
    DAILY_CAP,
    how_doing,
    local_today,
    progress_dict,
    resolve_timezone,
    stamp_local_date,
    stars_today_dict,
)

router = APIRouter(prefix="/api/games")
children_router = APIRouter(prefix="/api/children")


def _child(db: Session, user: Any, child_id: int) -> Any:
    child: Any = db.query(Child).filter(Child.id == child_id).first()
    if child is None:
        return None
    require_access(db, user, child)
    return child


def _no_child():
    return error_response(status.HTTP_404_NOT_FOUND, "Child not found", "child_not_found")


def _no_game():
    return error_response(status.HTTP_404_NOT_FOUND, "Game not found", "game_not_found")


def _game_or_none(db: Session, slug: str) -> Any:
    game: Any = db.query(LearnGame).filter(LearnGame.slug == slug).first()
    if game is None or game.status == "hidden":
        return None
    return game


def _progress_row(db: Session, child_id: int, game_slug: str) -> Any:
    return (
        db.query(ChildGameProgress)
        .filter(ChildGameProgress.child_id == child_id, ChildGameProgress.game_slug == game_slug)
        .first()
    )


def _played_today(db: Session, child_id: int, game_slug: str, day, zone) -> bool:
    sessions: Any = (
        db.query(PlaySession)
        .filter(PlaySession.child_id == child_id, PlaySession.game_slug == game_slug)
        .all()
    )
    for session in sessions:
        stamp = session.ended_at or session.started_at
        if stamp is not None and stamp_local_date(stamp, zone) == day:
            return True
    progress = _progress_row(db, child_id, game_slug)
    return bool(
        progress is not None
        and progress.last_played_at is not None
        and stamp_local_date(progress.last_played_at, zone) == day
    )


def _child_state(game: Any, child_id: Optional[int], progress: Any, played_today: bool) -> str:
    if game.status == "coming_soon":
        return "sleeping"
    if child_id is None:
        return "new"
    if played_today:
        return "played_today"
    if progress is not None and (progress.last_played_at is not None or (progress.completed_stops or [])):
        return "played"
    if progress is not None:
        return "played"
    return "new"


def _progress_label(game: Any, progress: Any, stops: List[Any]) -> Optional[str]:
    if not game.is_path or progress is None:
        return None
    current = int(progress.current_stop or 1)
    title = next((stop["title"] for stop in stops if stop["index"] == current), None)
    if title is None:
        return None
    return f"{title} · stop {current} of {len(stops)}"


def game_card(
    db: Session,
    game: Any,
    child_id: Optional[int],
    day,
    zone=None,
    owner_user_id: Optional[int] = None,
) -> Dict[str, Any]:
    progress = _progress_row(db, child_id, game.slug) if child_id is not None else None
    stops = stops_for_play(db, game.slug, owner_user_id) if game.is_path else []
    played_today = _played_today(db, child_id, game.slug, day, zone) if child_id is not None else False
    started = progress is not None
    return {
        "slug": game.slug,
        "name": game.name,
        "short_description": game.short_description,
        "kind": game.kind,
        "tile_url": game.tile_url,
        "status": game.status,
        "uses_lessons": bool(game.uses_lessons),
        "is_path": bool(game.is_path),
        "child_state": _child_state(game, child_id, progress, played_today),
        "progress_label": _progress_label(game, progress, stops) if started else None,
    }


@router.get("/catalog", response_model=None)
def games_catalog(
    child_id: Optional[int] = None,
    tz: Optional[str] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    child = None
    if child_id is not None:
        child = _child(db, current_user, child_id)
        if child is None:
            return _no_child()
    zone = resolve_timezone(db, int(current_user.id), query_tz=tz)
    db.commit()
    day = local_today(zone)
    if child is None:
        stars = {"earned": 0, "cap": DAILY_CAP, "balance": 0}
    else:
        stars = stars_today_dict(db, child.id, day)
    topics: Any = db.query(GameTopic).order_by(GameTopic.sort_order, GameTopic.slug).all()
    games: Any = (
        db.query(LearnGame)
        .filter(LearnGame.status != "hidden")
        .order_by(LearnGame.sort_order, LearnGame.slug)
        .all()
    )
    by_topic: Dict[str, List[Any]] = {}
    for game in games:
        by_topic.setdefault(game.topic_slug, []).append(game)
    games_by_slug = {game.slug: game for game in games}
    child_key = child.id if child is not None else None
    authored_games: List[Dict[str, Any]] = []
    packs = (
        db.query(LearnGamePack)
        .filter(LearnGamePack.status == "live", LearnGamePack.owner_user_id == int(current_user.id))
        .order_by(LearnGamePack.id.desc())
        .all()
    )
    for pack in packs:
        game = games_by_slug.get(pack.game_slug)
        if game is None:
            continue
        payload = pack.payload or {}
        age_range = payload.get("age_range") or ""
        if child is not None and child.age is not None and payload.get("age_min") is not None and payload.get("age_max") is not None:
            if not (int(payload["age_min"]) <= int(child.age) <= int(payload["age_max"])):
                continue
        card = game_card(db, game, child_key, day, zone, int(current_user.id))
        card["name"] = pack.title
        description = pack.parent_description or game.short_description
        card["short_description"] = f"Ages {age_range}. {description}" if age_range else description
        authored_games.append(card)
    topic_rows = [
        {
            "slug": "authored-games",
            "name": "Authored Games",
            "icon_url": None,
            "games": authored_games,
        }
    ]
    topic_rows.extend(
        {
            "slug": topic.slug,
            "name": topic.name,
            "icon_url": topic.icon_url,
            "games": [game_card(db, game, child_key, day, zone, int(current_user.id)) for game in by_topic.get(topic.slug, [])],
        }
        for topic in topics
    )
    return {
        "stars_today": stars,
        "topics": topic_rows,
    }


@router.get("/{slug}", response_model=None)
def game_detail(
    slug: str,
    child_id: Optional[int] = None,
    tz: Optional[str] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    game = _game_or_none(db, slug)
    if game is None:
        return _no_game()
    child = None
    if child_id is not None:
        child = _child(db, current_user, child_id)
        if child is None:
            return _no_child()
    zone = resolve_timezone(db, int(current_user.id), query_tz=tz)
    db.commit()
    day = local_today(zone)
    owner_id = int(current_user.id)
    stops = stops_for_play(db, game.slug, owner_id)
    progress = _progress_row(db, child.id, game.slug) if child is not None else None
    return {
        "game": game_card(db, game, child.id if child is not None else None, day, zone, owner_id),
        "stops": stops,
        "packs": packs_for_play(db, game.slug, owner_id),
        "progress": progress_dict(progress),
    }


@children_router.get("/{child_id}/games/{slug}/path", response_model=None)
def game_path(
    child_id: int,
    slug: str,
    tz: Optional[str] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    child = _child(db, current_user, child_id)
    if child is None:
        return _no_child()
    game = _game_or_none(db, slug)
    if game is None:
        return _no_game()
    resolve_timezone(db, int(current_user.id), query_tz=tz)
    db.commit()
    stops = stops_for_play(db, game.slug, int(current_user.id))
    progress = _progress_row(db, child.id, game.slug)
    current_stop = int(progress.current_stop or 1) if progress is not None else 1
    completed = {int(value) for value in ((progress.completed_stops if progress is not None else None) or [])}
    current_row = next((stop for stop in stops if stop["index"] == current_stop), stops[0] if stops else None)
    path_stops = []
    for stop in stops:
        if stop["index"] in completed:
            state = "done"
        elif stop["index"] == current_stop:
            state = "current"
        elif stop["index"] == current_stop + 1:
            state = "next"
        else:
            state = "later"
        path_stops.append({"index": stop["index"], "title": stop["title"], "state": state})
    answers: Any = (
        db.query(AnswerEvent)
        .join(PlaySession, PlaySession.id == AnswerEvent.session_id)
        .filter(AnswerEvent.child_id == child.id, PlaySession.game_slug == game.slug)
        .order_by(AnswerEvent.answered_at.desc(), AnswerEvent.id.desc())
        .limit(10)
        .all()
    )
    answers = list(reversed(answers))
    return {
        "game_name": game.name,
        "total_stops": len(stops),
        "done_count": len(completed),
        "stops": path_stops,
        "current": {
            "index": current_row["index"] if current_row is not None else 1,
            "title": current_row["title"] if current_row is not None else game.name,
            "learning_now": current_row["parent_description"] if current_row is not None else "",
            "how_doing": how_doing(answers),
        },
    }


@children_router.get("/{child_id}/stars/today", response_model=None)
def stars_today(
    child_id: int,
    tz: Optional[str] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    child = _child(db, current_user, child_id)
    if child is None:
        return _no_child()
    zone = resolve_timezone(db, int(current_user.id), query_tz=tz)
    db.commit()
    return stars_today_dict(db, child.id, local_today(zone))
