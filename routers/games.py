from fastapi import APIRouter, Depends, HTTPException, status, UploadFile, File
from sqlalchemy.orm import Session
from fastapi.responses import JSONResponse
from datetime import datetime

from db.models import get_db, User, Skill, Game, GameQuestion, GameOption, GameAttempt, GameType, Child
from schemas.games import GameCreate, GameUpdate, GameSubmit, QuestionIn
from utils.auth import get_current_user, get_admin_user
from utils.file_handler import get_file_url, save_image, delete_file
from routers.child import require_verified, require_access

router = APIRouter(prefix="/api/game")

CORRECT_POINTS = 10
HINT_COST = 5
COMPLETION_BONUS = 25
CHOICE_TYPES = {GameType.QUIZ, GameType.IMAGE_GUESS}


def _as_game_type(value) -> GameType:
    if isinstance(value, GameType):
        return value
    if isinstance(value, str) and value in GameType.__members__:
        return GameType[value]
    return GameType(value)


def question_type_of(question: GameQuestion) -> GameType:
    if question.question_type is None:
        raise HTTPException(status_code=400, detail="Each question needs its own type")
    kind = _as_game_type(question.question_type)
    if kind == GameType.HYBRID:
        raise HTTPException(status_code=400, detail="Each question needs its own type")
    return kind


def resolved_question_type(item: QuestionIn, fallback: GameType = None) -> GameType:
    kind = item.question_type or fallback
    if kind is None or kind == GameType.HYBRID:
        raise HTTPException(status_code=400, detail="Each question needs its own type")
    return kind


def norm(value: str) -> str:
    return (value or "").strip().casefold()


def grade_answers(questions: dict, answers: list, pending_hints=None) -> dict:
    """Score one play. A hint recorded earlier counts even if the answer omits used_hint."""
    pending = set(pending_hints or [])
    correct_answers = 0
    hints_used = 0
    question_points = 0
    hinted = []
    results = []
    for answer in answers:
        question = questions[answer.question_id]
        used_hint = bool(getattr(answer, "used_hint", False)) or question.id in pending
        if used_hint:
            hints_used += 1
            hinted.append(question.id)
        if question_type_of(question) in CHOICE_TYPES:
            option = next((item for item in question.options if item.id == getattr(answer, "option_id", None)), None)
            correct = bool(option and option.is_correct)
        else:
            correct = norm(getattr(answer, "text", None) or "") == norm(question.answer)
        points = CORRECT_POINTS if correct else 0
        if used_hint:
            points -= HINT_COST
        if correct:
            correct_answers += 1
        question_points += points
        results.append({"question_id": question.id, "correct": correct})
    return {
        "correct_answers": correct_answers,
        "hints_used": hints_used,
        "hinted": hinted,
        "earned": question_points + COMPLETION_BONUS,
        "results": results,
    }


def apply_first_points(child: Child, earned: int, first: bool) -> int:
    """Leaderboard points only on the first finish. Never drop the child below zero."""
    if not first:
        return 0
    applied = earned
    if (child.points or 0) + earned < 0:
        applied = -(child.points or 0)
    child.points = (child.points or 0) + applied
    return applied


def check_question(game_type: GameType, question: QuestionIn):
    options = question.options or []
    if game_type in CHOICE_TYPES:
        correct = [option for option in options if option.is_correct]
        if len(options) < 2 or len(correct) != 1:
            raise HTTPException(status_code=400, detail="A choice question needs at least two options and one correct answer")
    elif game_type == GameType.SPELLING:
        if not question.answer or not question.letters:
            raise HTTPException(status_code=400, detail="Spelling needs an answer and a letter bank")
    elif game_type == GameType.DRAWING:
        if not question.answer:
            raise HTTPException(status_code=400, detail="Drawing needs the letter or word to draw")
    else:
        raise HTTPException(status_code=400, detail="Unknown question type")


def add_questions(db: Session, game: Game, questions: list, fallback: GameType = None):
    if not questions:
        raise HTTPException(status_code=400, detail="A game needs at least one question")
    fallback = fallback if fallback and fallback != GameType.HYBRID else None
    for item in questions:
        game_type = resolved_question_type(item, fallback)
        check_question(game_type, item)
        question = GameQuestion(
            game_id=game.id,
            text=item.text,
            hint=item.hint,
            answer=item.answer if game_type not in CHOICE_TYPES else None,
            letters=item.letters if game_type == GameType.SPELLING else None,
            question_type=game_type,
        )
        db.add(question)
        db.flush()
        if game_type in CHOICE_TYPES:
            for option in item.options or []:
                db.add(GameOption(question_id=question.id, text=option.text, is_correct=option.is_correct))


def question_dict(question: GameQuestion, reveal: bool = False):
    game_type = question_type_of(question)
    data = {
        "id": question.id,
        "question_type": game_type.name,
        "text": question.text,
        "image_url": get_file_url(question.image_url) if question.image_url else None,
        "has_hint": bool(question.hint),
        "options": [{
            "id": option.id,
            "text": option.text,
            **({"is_correct": option.is_correct} if reveal else {}),
        } for option in question.options],
    }
    if game_type == GameType.SPELLING:
        data["letters"] = question.letters
    if reveal:
        data["hint"] = question.hint
        data["answer"] = question.answer
    return data


def game_dict(game: Game, reveal: bool = False):
    return {
        "id": game.id,
        "skill_id": game.skill_id,
        "questions": [question_dict(question, reveal) for question in game.questions],
    }


@router.post("/skill/{skill_id}")
async def create_game(
    skill_id: int,
    data: GameCreate,
    current_user: User = Depends(get_admin_user),
    db: Session = Depends(get_db),
):
    skill = db.query(Skill).filter(Skill.id == skill_id).first()
    if not skill:
        raise HTTPException(status_code=404, detail="Skill not found")
    if skill.game:
        raise HTTPException(status_code=400, detail="This skill already has a game")
    fallback = data.game_type if data.game_type and data.game_type != GameType.HYBRID else None
    game = Game(skill_id=skill.id)
    db.add(game)
    try:
        db.flush()
        add_questions(db, game, data.questions, fallback)
        db.commit()
        db.refresh(game)
        return JSONResponse(game_dict(game, reveal=True), status_code=status.HTTP_201_CREATED)
    except HTTPException:
        db.rollback()
        raise
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/skill/{skill_id}")
async def get_game(
    skill_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    game = db.query(Game).filter(Game.skill_id == skill_id).first()
    if not game:
        raise HTTPException(status_code=404, detail="Game not found")
    reveal = bool(current_user.is_admin)
    return game_dict(game, reveal=reveal)


@router.patch("/{game_id}")
async def replace_questions(
    game_id: int,
    data: GameUpdate,
    current_user: User = Depends(get_admin_user),
    db: Session = Depends(get_db),
):
    game = db.query(Game).filter(Game.id == game_id).first()
    if not game:
        raise HTTPException(status_code=404, detail="Game not found")
    try:
        for question in list(game.questions):
            if question.image_url:
                delete_file(question.image_url)
            db.delete(question)
        db.flush()
        add_questions(db, game, data.questions)
        db.commit()
        db.refresh(game)
        return game_dict(game, reveal=True)
    except HTTPException:
        db.rollback()
        raise
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/{game_id}")
async def delete_game(
    game_id: int,
    current_user: User = Depends(get_admin_user),
    db: Session = Depends(get_db),
):
    game = db.query(Game).filter(Game.id == game_id).first()
    if not game:
        raise HTTPException(status_code=404, detail="Game not found")
    image_urls = [question.image_url for question in game.questions if question.image_url]
    db.delete(game)
    db.commit()
    for image_url in image_urls:
        delete_file(image_url)
    return {"detail": "Game deleted"}


@router.post("/questions/{question_id}/image")
async def upload_question_image(
    question_id: int,
    image_file: UploadFile = File(...),
    current_user: User = Depends(get_admin_user),
    db: Session = Depends(get_db),
):
    question = db.query(GameQuestion).filter(GameQuestion.id == question_id).first()
    if not question:
        raise HTTPException(status_code=404, detail="Question not found")
    old_image = question.image_url
    new_image = await save_image(image_file)
    question.image_url = new_image
    try:
        db.commit()
        db.refresh(question)
        if old_image:
            delete_file(old_image)
        return question_dict(question, reveal=True)
    except Exception as e:
        db.rollback()
        delete_file(new_image)
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/questions/{question_id}/hint")
async def get_hint(
    question_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    question = db.query(GameQuestion).filter(GameQuestion.id == question_id).first()
    if not question or not question.hint:
        raise HTTPException(status_code=404, detail="Hint not found")
    return {"question_id": question.id, "hint": question.hint}


@router.post("/submit")
async def submit_game(
    data: GameSubmit,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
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

    first = db.query(GameQuestion).filter(GameQuestion.id == question_ids[0]).first()
    if not first:
        raise HTTPException(status_code=404, detail="Question not found")
    game = first.game
    questions = {question.id: question for question in game.questions}
    if set(question_ids) != set(questions):
        raise HTTPException(status_code=400, detail="Answer every question in the game once")
    if any(question_type_of(question) == GameType.IMAGE_GUESS and not question.image_url for question in questions.values()):
        raise HTTPException(status_code=400, detail="A picture question needs an uploaded image")

    previous = db.query(GameAttempt).filter(
        GameAttempt.child_id == child.id,
        GameAttempt.game_id == game.id,
        GameAttempt.completed == True,
    ).first()
    if previous:
        return {
            "message": "Game already completed",
            "points_earned": 0,
            "score": previous.score,
            "child_points": child.points,
        }

    correct_answers = 0
    hints_used = 0
    question_points = 0
    results = []
    for answer in data.answers:
        question = questions[answer.question_id]
        if answer.used_hint and not question.hint:
            raise HTTPException(status_code=400, detail=f"Question {question.id} has no hint")
        if answer.used_hint:
            hints_used += 1

        if question_type_of(question) in CHOICE_TYPES:
            if not answer.option_id:
                raise HTTPException(status_code=400, detail="Choice questions need an option")
            option = next((item for item in question.options if item.id == answer.option_id), None)
            if not option:
                raise HTTPException(status_code=400, detail="That option is not on this question")
            correct = bool(option.is_correct)
        else:
            if not answer.text:
                raise HTTPException(status_code=400, detail="This question needs a text answer")
            correct = norm(answer.text) == norm(question.answer)

        points = CORRECT_POINTS if correct else 0
        if answer.used_hint:
            points -= HINT_COST
        if correct:
            correct_answers += 1
        question_points += points
        results.append({"question_id": question.id, "correct": correct, "points": points})

    bonus = COMPLETION_BONUS
    earned = question_points + bonus
    applied = earned
    if (child.points or 0) + earned < 0:
        applied = -(child.points or 0)
    child.points = (child.points or 0) + applied

    attempt = GameAttempt(
        child_id=child.id,
        game_id=game.id,
        score=earned,
        completed=True,
        completed_at=datetime.now(),
    )
    db.add(attempt)
    try:
        db.commit()
        db.refresh(child)
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))

    return {
        "game_id": game.id,
        "child_id": child.id,
        "total_questions": len(questions),
        "correct_answers": correct_answers,
        "hints_used": hints_used,
        "question_points": question_points,
        "hint_cost": hints_used * HINT_COST,
        "completion_bonus": bonus,
        "points_earned": applied,
        "child_points": child.points,
        "results": results,
    }


@router.get("/attempts/{child_id}")
async def list_attempts(
    child_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    child = db.query(Child).filter(Child.id == child_id).first()
    if not child:
        raise HTTPException(status_code=404, detail="Child not found")
    require_access(db, current_user, child)
    attempts = db.query(GameAttempt).filter(GameAttempt.child_id == child.id).order_by(GameAttempt.id.desc()).all()
    return {"attempts": [{
        "id": item.id,
        "game_id": item.game_id,
        "score": item.score,
        "completed": item.completed,
        "completed_at": item.completed_at.isoformat() if item.completed_at else None,
    } for item in attempts]}
