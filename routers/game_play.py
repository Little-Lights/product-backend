"""Playing a lesson's game, one question at a time, without progress dots.

The play payload has no step count to show; the app moves through the
questions in the order given. POST /play/submit records every play, win or
loss, and puts jar coins on a win. Main's POST /api/game/submit is unchanged.
"Show me" (screen 48) is recorded here, so a submit counts the hint even if the
app forgets to send used_hint. The hint cost and leaderboard are main's.
"""
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from db.models import Child, Game, GameAttempt, GameHintUse, GameQuestion, MiniGamePlay, User, get_db
from routers.child import require_access, require_verified
from routers.games import CHOICE_TYPES, HINT_COST, apply_first_points, game_dict, grade_answers, norm, question_type_of
from schemas.games import MiniHint, MiniSubmit, PlaySubmit
from schemas.learning_extra import AnswerCheck, HintUse
from utils.auth import get_current_user
from utils.coins import NotEnoughCoins, ReusedId, grant_answer, grant_game, jar_dict, prefs_for, spend
from utils.errors import error_response
from utils.notify import notify_circle, safe_notify
from utils.personalize import next_skills

router = APIRouter(prefix="/api/game")


def _child(db: Session, user: Any, child_id: int) -> Any:
    child: Any = db.query(Child).filter(Child.id == child_id).first()
    if child is None:
        return None
    require_access(db, user, child)
    return child


def _completed(db: Session, child_id: int, game_id: int) -> Any:
    return db.query(GameAttempt).filter(
        GameAttempt.child_id == child_id,
        GameAttempt.game_id == game_id,
        GameAttempt.completed == True,  # noqa: E712
    ).first()


def _pending_hints(db: Session, child_id: int, question_ids: list) -> list:
    rows: Any = db.query(GameHintUse.question_id).filter(
        GameHintUse.child_id == child_id,
        GameHintUse.attempt_id == None,  # noqa: E711
        GameHintUse.question_id.in_(question_ids),
    ).all()
    return sorted({row[0] for row in rows})


@router.get("/skill/{skill_id}/play", response_model=None)
def play_game(
    skill_id: int,
    child_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """What the quiz screens need for this child: the questions (answers hidden),
    whether the child already finished this game, and hints already used."""
    require_verified(current_user)
    child = _child(db, current_user, child_id)
    if child is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Child not found", "child_not_found")
    game: Any = db.query(Game).filter(Game.skill_id == skill_id).first()
    if game is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Game not found", "game_not_found")
    finished = _completed(db, child.id, game.id)
    body = game_dict(game, reveal=False)
    body["questions"] = sorted(body["questions"], key=lambda item: item["id"])
    return {
        "child_id": child.id,
        "done": finished is not None,
        "score": finished.score if finished is not None else None,
        "hinted_question_ids": _pending_hints(db, child.id, [q["id"] for q in body["questions"]]),
        "game": body,
    }


@router.post("/questions/{question_id}/hint/use", response_model=None)
def use_hint(
    question_id: int,
    data: HintUse,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """'Show me': returns the hint (and, for picture choices, which option to light up)
    and remembers it, so the hint cost is counted on submit."""
    require_verified(current_user)
    child = _child(db, current_user, data.child_id)
    if child is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Child not found", "child_not_found")
    question: Any = db.query(GameQuestion).filter(GameQuestion.id == question_id).first()
    if question is None or not question.hint:
        return error_response(status.HTTP_404_NOT_FOUND, "Hint not found", "hint_not_found")
    recorded = False
    if _completed(db, child.id, question.game_id) is None and not _pending_hints(db, child.id, [question.id]):
        db.add(GameHintUse(child_id=child.id, question_id=question.id))
        db.commit()
        recorded = True
    show_option_id = None
    if question_type_of(question) in CHOICE_TYPES:
        show_option_id = next((option.id for option in question.options if option.is_correct), None)
    return {
        "question_id": question.id,
        "hint": question.hint,
        "show_option_id": show_option_id,
        "hint_cost": HINT_COST,
        "recorded": recorded,
    }


@router.post("/questions/{question_id}/check", response_model=None)
def check_answer(
    question_id: int,
    data: AnswerCheck,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Right or not, for one answer, so the screen can react straight away.
    Nothing is scored here; the game is scored once on submit."""
    require_verified(current_user)
    child = _child(db, current_user, data.child_id)
    if child is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Child not found", "child_not_found")
    question: Any = db.query(GameQuestion).filter(GameQuestion.id == question_id).first()
    if question is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Question not found", "question_not_found")
    if question_type_of(question) in CHOICE_TYPES:
        if not data.option_id:
            return error_response(status.HTTP_400_BAD_REQUEST, "Choice questions need an option", "option_required")
        option = next((item for item in question.options if item.id == data.option_id), None)
        if option is None:
            return error_response(status.HTTP_400_BAD_REQUEST, "That option is not on this question", "wrong_option")
        correct = bool(option.is_correct)
    else:
        if not data.text:
            return error_response(status.HTTP_400_BAD_REQUEST, "This question needs a text answer", "text_required")
        correct = norm(data.text) == norm(question.answer)
    return {"question_id": question.id, "correct": correct}


MINI_KEYS = ("rain", "order", "snack", "quiz", "guess", "spell", "trace")
MINI_TITLES = {
    "rain": "Dress Pip for rain",
    "order": "Wash hands",
    "snack": "Snack time",
    "quiz": "Quiz",
    "guess": "Guess the picture",
    "spell": "Spelling",
    "trace": "Draw / Trace",
}
HINT_COIN = 1


def _day_stamp() -> str:
    return datetime.now().strftime("%Y%m%d")


def _won(correct: Any, total: Any) -> bool:
    if correct is None or total is None:
        return False
    try:
        correct_n = int(correct)
        total_n = int(total)
    except (TypeError, ValueError):
        return False
    return total_n > 0 and correct_n * 2 >= total_n


@router.post("/play/submit", response_model=None)
def submit_play(
    data: PlaySubmit,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Save every play. Jar coins on a win, once a day. Leaderboard points only on the first finish."""
    require_verified(current_user)
    child = db.query(Child).filter(Child.id == data.child_id).first()
    if not child:
        raise HTTPException(status_code=404, detail="Child not found")
    require_access(db, current_user, child)
    if not data.answers:
        raise HTTPException(status_code=400, detail="No answers submitted")

    question_ids = [answer.question_id for answer in data.answers]
    if len(question_ids) != len(set(question_ids)):
        raise HTTPException(status_code=400, detail="Each question can be answered once")

    game: Any = db.query(Game).filter(Game.skill_id == data.skill_id).first()
    if game is None:
        raise HTTPException(status_code=404, detail="Game not found")
    questions = {question.id: question for question in game.questions}
    if set(question_ids) != set(questions):
        raise HTTPException(status_code=400, detail="Answer every question in the game once")

    hint_rows: Any = db.query(GameHintUse.question_id).filter(
        GameHintUse.child_id == child.id,
        GameHintUse.attempt_id == None,  # noqa: E711
        GameHintUse.question_id.in_(question_ids),
    ).all()
    pending_hints = {row[0] for row in hint_rows}
    graded = grade_answers(questions, data.answers, pending_hints)
    won = _won(graded["correct_answers"], len(questions))

    previous = db.query(GameAttempt).filter(
        GameAttempt.child_id == child.id,
        GameAttempt.game_id == game.id,
        GameAttempt.completed == True,  # noqa: E712
    ).first()
    first = previous is None
    points_earned = apply_first_points(child, graded["earned"], first)

    attempt = GameAttempt(
        child_id=child.id,
        game_id=game.id,
        score=graded["earned"] if first else 0,
        completed=True,
        completed_at=datetime.now(),
        hints_used=graded["hints_used"],
        hint_question_ids=graded["hinted"],
        correct_answers=graded["correct_answers"],
        total_questions=len(questions),
    )
    db.add(attempt)
    db.flush()
    if pending_hints:
        db.query(GameHintUse).filter(
            GameHintUse.child_id == child.id,
            GameHintUse.attempt_id == None,  # noqa: E711
            GameHintUse.question_id.in_(list(pending_hints)),
        ).update({"attempt_id": attempt.id}, synchronize_session=False)

    if won:
        prefs, coins_earned = grant_game(
            db, child.id, f"g{game.id}c{child.id}d{_day_stamp()}", str(game.id), current_user.id,
        )
    else:
        prefs = prefs_for(db, child.id, lock=True)
        coins_earned = 0
    try:
        db.commit()
        db.refresh(child)
        db.refresh(attempt)
        db.refresh(prefs)
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))

    skill_title = game.skill.title if getattr(game, "skill", None) and game.skill else "a lesson"
    child_name = (child.name or "").split()[0] if child.name else "Your child"
    safe_notify(
        notify_circle,
        db,
        child,
        skip_id=current_user.id,
        category="learning",
        kind="lesson_played",
        title="Lesson finished",
        body=f"{child_name} finished {skill_title}.",
        href="/learn/progress",
        actor_id=current_user.id,
        data={"skill_id": game.skill_id, "attempt_id": attempt.id, "won": won},
    )

    return {
        "attempt_id": attempt.id,
        "game_id": game.id,
        "skill_id": game.skill_id,
        "child_id": child.id,
        "won": won,
        "correct_answers": graded["correct_answers"],
        "total_questions": len(questions),
        "hints_used": graded["hints_used"],
        "results": graded["results"],
        "coins_earned": coins_earned,
        "jar": jar_dict(prefs),
        "points_earned": points_earned,
        "child_points": child.points,
        "next_skills": next_skills(db, child, game.skill) if game.skill is not None else [],
    }


@router.post("/mini/submit", response_model=None)
def submit_mini(
    data: MiniSubmit,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Save one Pip mini-game. A win adds jar coins once that day. A loss adds nothing and takes nothing."""
    require_verified(current_user)
    child = db.query(Child).filter(Child.id == data.child_id).first()
    if not child:
        raise HTTPException(status_code=404, detail="Child not found")
    require_access(db, current_user, child)
    if data.game_key not in MINI_KEYS:
        raise HTTPException(status_code=400, detail="Unknown mini game")
    db.add(MiniGamePlay(child_id=child.id, game_key=data.game_key, won=bool(data.won)))
    if data.won:
        prefs, coins_earned = grant_game(
            db, child.id, f"m{data.game_key}c{child.id}d{_day_stamp()}", data.game_key, current_user.id,
        )
    else:
        prefs = prefs_for(db, child.id, lock=True)
        coins_earned = 0
    try:
        db.commit()
        db.refresh(prefs)
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))
    return {"won": bool(data.won), "coins_earned": coins_earned, "jar": jar_dict(prefs)}


@router.post("/mini/hint", response_model=None)
def spend_hint(
    data: MiniHint,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """A hint costs one jar coin. The same ref_id is free the second time, so a retry is not charged twice."""
    require_verified(current_user)
    child = db.query(Child).filter(Child.id == data.child_id).first()
    if not child:
        raise HTTPException(status_code=404, detail="Child not found")
    require_access(db, current_user, child)
    if data.game_key not in MINI_KEYS:
        raise HTTPException(status_code=400, detail="Unknown mini game")
    ref = data.ref_id.strip()
    if not ref or len(ref) > 36:
        raise HTTPException(status_code=400, detail="Hint ref must be 1 to 36 characters")
    try:
        prefs, created = spend(db, child.id, HINT_COIN, "SPEND_HINT", ref, data.game_key, current_user.id)
        db.commit()
        db.refresh(prefs)
    except NotEnoughCoins:
        db.rollback()
        return error_response(status.HTTP_409_CONFLICT, "Not enough coins yet.", "not_enough_coins")
    except ReusedId:
        db.rollback()
        return error_response(status.HTTP_409_CONFLICT, "That hint was already used.", "reused_id")
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))
    return {"spent": HINT_COIN if created else 0, "jar": jar_dict(prefs)}


@router.post("/mini/point", response_model=None)
def grant_point(
    data: MiniHint,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """One right answer adds one coin to the jar. The same ref_id does not add a second coin."""
    require_verified(current_user)
    child = db.query(Child).filter(Child.id == data.child_id).first()
    if not child:
        raise HTTPException(status_code=404, detail="Child not found")
    require_access(db, current_user, child)
    if data.game_key not in MINI_KEYS:
        raise HTTPException(status_code=400, detail="Unknown mini game")
    ref = data.ref_id.strip()
    if not ref or len(ref) > 36:
        raise HTTPException(status_code=400, detail="Point ref must be 1 to 36 characters")
    try:
        prefs, coins_earned = grant_answer(db, child.id, ref, data.game_key, current_user.id)
        db.commit()
        db.refresh(prefs)
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))
    return {"coins_earned": coins_earned, "jar": jar_dict(prefs)}


@router.get("/children/{child_id}/results", response_model=None)
def play_results(
    child_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """The latest lesson plays and Pip mini-game plays, newest first. For a later progress screen."""
    require_verified(current_user)
    child = db.query(Child).filter(Child.id == child_id).first()
    if not child:
        raise HTTPException(status_code=404, detail="Child not found")
    require_access(db, current_user, child)
    attempts: Any = db.query(GameAttempt).filter(GameAttempt.child_id == child.id).order_by(GameAttempt.id.desc()).limit(50).all()
    minis: Any = db.query(MiniGamePlay).filter(MiniGamePlay.child_id == child.id).order_by(MiniGamePlay.id.desc()).limit(50).all()
    rows = []
    for attempt in attempts:
        game = attempt.game
        skill = game.skill if game is not None else None
        at = attempt.completed_at or attempt.created_at
        rows.append((at or datetime.min, attempt.id, {
            "kind": "lesson",
            "skill_id": game.skill_id if game is not None else None,
            "game_key": None,
            "title": skill.title if skill is not None else None,
            "won": _won(attempt.correct_answers, attempt.total_questions),
            "correct_answers": attempt.correct_answers,
            "total_questions": attempt.total_questions,
            "at": at.isoformat() if at else None,
        }))
    for play in minis:
        rows.append((play.created_at or datetime.min, play.id, {
            "kind": "mini",
            "skill_id": None,
            "game_key": play.game_key,
            "title": MINI_TITLES.get(play.game_key, play.game_key),
            "won": bool(play.won),
            "correct_answers": None,
            "total_questions": None,
            "at": play.created_at.isoformat() if play.created_at else None,
        }))
    rows.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return {"results": [item[2] for item in rows[:50]]}
