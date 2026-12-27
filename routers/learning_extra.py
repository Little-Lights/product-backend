"""Learn screens: multi-category lessons, counts per category, the lesson library,
adding several lessons at once, and a child's lesson progress.

Additive to routers/learning.py and included before it in main.py, so
/categories/summary is not read as /categories/{category_id}.
No streaks and no diagnostic scores here.
"""
from typing import Any, Dict, List, Optional, Set

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from db.models import Category, Child, GameAttempt, ScheduleSkillChild, Skill, User, get_db
from routers.child import require_access, require_editor, require_verified
from routers.learning import schedule_dict, skill_dict
from schemas.learning_extra import ScheduleBulkCreate, SkillCategoriesSet
from utils.age_ranges import age_range_list, skill_fits_age
from utils.auth import get_admin_user, get_current_user
from utils.errors import error_response
from utils.file_handler import get_file_url
from utils.personalize import build_feed

router = APIRouter(prefix="/api/learning")


def category_ids_of(skill: Any, known: Optional[Set[int]] = None) -> List[int]:
    """Main category first, then the extra ones that still exist."""
    ids = [skill.category_id] if skill.category_id is not None else []
    for value in skill.category_ids or []:
        if value not in ids and (known is None or value in known):
            ids.append(value)
    return ids


def _child_for(db: Session, user: Any, child_id: int, edit: bool = False) -> Any:
    child: Any = db.query(Child).filter(Child.id == child_id).first()
    if child is None:
        return None
    if edit:
        require_editor(db, user, child)
    else:
        require_access(db, user, child)
    return child


def _done_skill_ids(db: Session, child_id: int) -> Set[int]:
    rows: Any = db.query(GameAttempt).filter(
        GameAttempt.child_id == child_id,
        GameAttempt.completed == True,  # noqa: E712
    ).all()
    return {row.game.skill_id for row in rows if row.game is not None}


def _scheduled_skill_ids(db: Session, child_id: int) -> Set[int]:
    rows: Any = db.query(ScheduleSkillChild.skill_id).filter(ScheduleSkillChild.child_id == child_id).all()
    return {row[0] for row in rows}


def _not_found(what: str) -> JSONResponse:
    code = what.lower() + "_not_found"
    return error_response(status.HTTP_404_NOT_FOUND, f"{what} not found", code)


@router.put("/skills/{skill_id}/categories", response_model=None)
def set_skill_categories(
    skill_id: int,
    data: SkillCategoriesSet,
    current_user: User = Depends(get_admin_user),
    db: Session = Depends(get_db),
):
    """Admin. Set every category of a lesson. Each id must exist; the main category stays in."""
    skill: Any = db.query(Skill).filter(Skill.id == skill_id).first()
    if skill is None:
        return _not_found("Skill")
    wanted = list(dict.fromkeys(data.category_ids))
    known_rows: Any = db.query(Category.id).filter(Category.id.in_(wanted)).all() if wanted else []
    known = {row[0] for row in known_rows}
    missing = [value for value in wanted if value not in known]
    if missing:
        return error_response(
            status.HTTP_400_BAD_REQUEST, "Some categories don't exist.", "unknown_category", missing=missing
        )
    if skill.category_id not in wanted:
        return error_response(
            status.HTTP_400_BAD_REQUEST,
            "The lesson's main category must be in the list.",
            "main_category_missing",
            category_id=skill.category_id,
        )
    skill.category_ids = [value for value in wanted if value != skill.category_id]
    db.commit()
    db.refresh(skill)
    return skill_dict(skill)


@router.get("/categories/summary", response_model=None)
def category_summary(
    child_id: Optional[int] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Lesson count per category (a lesson counts in every category it is in).
    With child_id: how many of those are on the child's list and how many are done."""
    require_verified(current_user)
    child = None
    if child_id is not None:
        child = _child_for(db, current_user, child_id)
        if child is None:
            return _not_found("Child")
    categories: Any = db.query(Category).order_by(Category.name).all()
    known = {category.id for category in categories}
    members: Dict[int, Set[int]] = {category.id: set() for category in categories}
    all_skills: Any = db.query(Skill).all()
    for skill in all_skills:
        for value in category_ids_of(skill, known):
            members[value].add(skill.id)
    added = _scheduled_skill_ids(db, child.id) if child is not None else set()
    done = _done_skill_ids(db, child.id) if child is not None else set()
    authored_ids = {skill.id for skill in all_skills if skill.created_by == current_user.id}
    result = [{
        "id": -1,
        "name": "Authored Lessons",
        "description": "Lessons you made in the studio.",
        "thumbnail_url": None,
        "lesson_count": len(authored_ids),
    }]
    if child is not None:
        result[0]["added_count"] = len(authored_ids & added)
        result[0]["done_count"] = len(authored_ids & done)
    for category in categories:
        item: Dict[str, Any] = {
            "id": category.id,
            "name": category.name,
            "description": category.description,
            "thumbnail_url": get_file_url(category.thumbnail_url) if category.thumbnail_url else None,
            "lesson_count": len(members[category.id]),
        }
        if child is not None:
            item["added_count"] = len(members[category.id] & added)
            item["done_count"] = len(members[category.id] & done)
        result.append(item)
    return {"child_id": child_id, "categories": result}


@router.get("/age-ranges", response_model=None)
def list_age_ranges(current_user: User = Depends(get_current_user)):
    require_verified(current_user)
    return {"age_ranges": age_range_list()}


@router.get("/library", response_model=None)
def lesson_library(
    q: Optional[str] = None,
    category_id: Optional[int] = None,
    child_id: Optional[int] = None,
    age_fit: Optional[bool] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Browse lessons: search by title, filter by any of a lesson's categories,
    and with child_id mark which are already added and which are done."""
    require_verified(current_user)
    child = None
    if child_id is not None:
        child = _child_for(db, current_user, child_id)
        if child is None:
            return _not_found("Child")
    query = db.query(Skill)
    if q and q.strip():
        query = query.filter(Skill.title.ilike(f"%{q.strip()}%"))
    skills: Any = query.order_by(Skill.title).all()
    if category_id == -1:
        skills = [skill for skill in skills if skill.created_by == current_user.id]
    elif category_id is not None:
        skills = [skill for skill in skills if category_id in category_ids_of(skill)]
    added = _scheduled_skill_ids(db, child.id) if child is not None else set()
    done = _done_skill_ids(db, child.id) if child is not None else set()
    items = []
    for skill in skills:
        fits = True if child is None else skill_fits_age(child.age, skill.age_min, skill.age_max)
        if age_fit and child is not None and not fits and skill.created_by != current_user.id:
            continue
        item = skill_dict(skill)
        item["game_id"] = skill.game.id if skill.game else None
        item["question_count"] = len(skill.game.questions) if skill.game else 0
        if child is not None:
            item["added"] = skill.id in added
            item["done"] = skill.id in done
            item["age_fit"] = fits
        items.append(item)
    return {"child_id": child_id, "age": child.age if child is not None else None, "skills": items}


@router.get("/children/{child_id}/feed", response_model=None)
def child_feed(
    child_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Personalized home feed: continue in-progress work, then ranked lessons."""
    require_verified(current_user)
    child = _child_for(db, current_user, child_id)
    if child is None:
        return _not_found("Child")
    return build_feed(db, child)


@router.post("/schedule/bulk", status_code=status.HTTP_201_CREATED, response_model=None)
def bulk_add_schedule(
    data: ScheduleBulkCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Add several lessons to a child's week in one go. All or nothing: if any lesson
    doesn't exist, nothing is added. Lessons already on the week are skipped, not doubled."""
    require_verified(current_user)
    user: Any = current_user
    child = _child_for(db, user, data.child_id, edit=True)
    if child is None:
        return _not_found("Child")
    wanted = list(dict.fromkeys(data.skill_ids))
    found_rows: Any = db.query(Skill.id).filter(Skill.id.in_(wanted)).all()
    found = {row[0] for row in found_rows}
    missing = [value for value in wanted if value not in found]
    if missing:
        return error_response(
            status.HTTP_404_NOT_FOUND, "Some lessons don't exist. Nothing was added.", "skill_not_found",
            missing=missing,
        )
    already = _scheduled_skill_ids(db, child.id)
    skipped: List[Dict[str, Any]] = []
    seen: Set[int] = set()
    for value in data.skill_ids:
        if value in seen:
            skipped.append({"skill_id": value, "reason": "repeated_in_request"})
        elif value in already:
            skipped.append({"skill_id": value, "reason": "already_added"})
        seen.add(value)
    new_items: List[Any] = []
    for value in wanted:
        if value in already:
            continue
        item = ScheduleSkillChild(
            user_id=user.id, child_id=child.id, skill_id=value, days=data.days, time_of_day=data.time_of_day
        )
        db.add(item)
        new_items.append(item)
    try:
        db.commit()
    except Exception:
        db.rollback()
        return error_response(status.HTTP_400_BAD_REQUEST, "Could not save that. Nothing was added.", "save_failed")
    for item in new_items:
        db.refresh(item)
    return JSONResponse(
        {"added": [schedule_dict(item) for item in new_items], "skipped": skipped},
        status_code=status.HTTP_201_CREATED,
    )


@router.get("/children/{child_id}/progress", response_model=None)
def child_progress(
    child_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """How the child is getting on with the lessons on their week: plays, best score, hints.
    Plain counts only; nothing here can be lost (no streaks)."""
    require_verified(current_user)
    child = _child_for(db, current_user, child_id)
    if child is None:
        return _not_found("Child")
    schedule: Any = db.query(ScheduleSkillChild).filter(ScheduleSkillChild.child_id == child.id).all()
    attempts: Any = db.query(GameAttempt).filter(GameAttempt.child_id == child.id).all()
    by_skill: Dict[int, List[Any]] = {}
    for attempt in attempts:
        if attempt.game is not None:
            by_skill.setdefault(attempt.game.skill_id, []).append(attempt)
    lessons = []
    for item in schedule:
        plays = by_skill.get(item.skill_id, [])
        done = [play for play in plays if play.completed]
        lessons.append({
            "schedule_id": item.id,
            "skill_id": item.skill_id,
            "title": item.skill.title if item.skill else None,
            "plays": len(plays),
            "done": bool(done),
            "last_score": done[-1].score if done else None,
            "hints_used": sum(play.hints_used or 0 for play in plays),
            "correct_answers": sum(play.correct_answers or 0 for play in plays),
            "questions_answered": sum(play.total_questions or 0 for play in plays),
        })
    return {
        "child_id": child.id,
        "lessons_total": len(lessons),
        "lessons_done": sum(1 for lesson in lessons if lesson["done"]),
        "hints_used": sum(lesson["hints_used"] for lesson in lessons),
        "lessons": lessons,
    }
