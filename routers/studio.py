from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from db.models import Category, Skill, User, get_db
from routers.child import require_verified
from routers.learning import skill_dict
from utils.age_ranges import age_range_list, ages_from_key, range_for_key
from utils.file_handler import delete_file
from studio.engine import (
    delete_draft,
    get_job,
    job_owned_by,
    keep_draft,
    list_jobs,
    media_path,
    replace_media,
    retry_job,
    revise_media,
    rewrite_part,
    start_job,
    update_lesson,
)
from studio.games import (
    _public,
    delete_published,
    get_chat,
    get_published,
    chat_owned_by,
    list_chats,
    list_published,
    list_studio_games,
    publish_chat,
    reply_to_chat,
    save_form_draft,
    start_chat,
    studio_game_options,
    update_published,
)
from studio.publish import approve
from utils.auth import get_current_user

router = APIRouter()


def _page() -> str:
    return (Path(__file__).resolve().parent.parent / "studio" / "page.html").read_text()


def _studio_user(current_user: User = Depends(get_current_user)) -> User:
    require_verified(current_user)
    return current_user


def _owned_job(job_id: str, user: User):
    job = get_job(job_id)
    if job is None or not job_owned_by(job, user.id, bool(user.is_admin)):
        return None
    return job


@router.get("/studio")
async def studio_page():
    return HTMLResponse(_page())


def _authored_skill(db: Session, skill_id: int, user: User):
    return db.query(Skill).filter(Skill.id == skill_id, Skill.created_by == user.id).first()


def _lesson_card(skill: Skill) -> dict:
    data = skill_dict(skill)
    data["category_name"] = skill.category.name if skill.category else ""
    data["question_count"] = len(skill.game.questions) if skill.game else 0
    return data


@router.get("/studio/lessons")
async def read_lessons(current_user: User = Depends(_studio_user), db: Session = Depends(get_db)):
    rows = (
        db.query(Skill)
        .filter(Skill.created_by == current_user.id)
        .order_by(Skill.id.desc())
        .all()
    )
    return {
        "lessons": [_lesson_card(skill) for skill in rows],
        "categories": [{"id": row.id, "name": row.name} for row in db.query(Category).order_by(Category.name).all()],
        "age_ranges": age_range_list(),
    }


@router.get("/studio/lessons/{skill_id}")
async def read_lesson(skill_id: int, current_user: User = Depends(_studio_user), db: Session = Depends(get_db)):
    skill = _authored_skill(db, skill_id, current_user)
    if skill is None:
        raise HTTPException(status_code=404, detail="Lesson not found")
    packed = _lesson_card(skill)
    packed["steps"] = skill_dict(skill, with_steps=True).get("steps", [])
    return packed


class LessonEdit(BaseModel):
    title: Optional[str] = None
    overview: Optional[str] = None
    category_id: Optional[int] = None
    age_range: Optional[str] = None


@router.patch("/studio/lessons/{skill_id}")
async def edit_lesson(
    skill_id: int,
    data: LessonEdit,
    current_user: User = Depends(_studio_user),
    db: Session = Depends(get_db),
):
    skill = db.query(Skill).filter(Skill.id == skill_id, Skill.created_by == current_user.id).first()
    if skill is None:
        raise HTTPException(status_code=404, detail="Lesson not found")
    if data.title is not None:
        title = data.title.strip()
        if not title:
            raise HTTPException(status_code=400, detail="Title cannot be empty")
        taken = db.query(Skill).filter(Skill.title == title, Skill.id != skill.id).first()
        if taken:
            raise HTTPException(status_code=400, detail="A lesson with this title already exists")
        skill.title = title
    if data.overview is not None:
        overview = data.overview.strip()
        if not overview:
            raise HTTPException(status_code=400, detail="Overview cannot be empty")
        skill.overview = overview
    if data.category_id is not None:
        category = db.query(Category).filter(Category.id == data.category_id).first()
        if category is None:
            raise HTTPException(status_code=400, detail="Pick an existing category")
        skill.category_id = category.id
        skill.category_ids = [category.id]
    if data.age_range is not None:
        chosen = range_for_key(data.age_range)
        if chosen is None:
            raise HTTPException(status_code=400, detail="Pick an age range")
        skill.age_min, skill.age_max = ages_from_key(chosen["key"])
    try:
        db.commit()
        db.refresh(skill)
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc))
    return _lesson_card(skill)


@router.delete("/studio/lessons/{skill_id}")
async def remove_lesson(skill_id: int, current_user: User = Depends(_studio_user), db: Session = Depends(get_db)):
    skill = db.query(Skill).filter(Skill.id == skill_id, Skill.created_by == current_user.id).first()
    if skill is None:
        raise HTTPException(status_code=404, detail="Lesson not found")
    thumbnail_url = skill.thumbnail_url
    video_url = skill.video_url
    step_thumbnails = [step.thumbnail_url for step in skill.steps if step.thumbnail_url]
    question_images = []
    if skill.game:
        question_images = [question.image_url for question in skill.game.questions if question.image_url]
    db.delete(skill)
    db.commit()
    for path in [thumbnail_url, video_url, *step_thumbnails, *question_images]:
        if path:
            delete_file(path)
    return {"deleted": True}


@router.get("/studio/jobs")
async def read_jobs(current_user: User = Depends(_studio_user)):
    return list_jobs(current_user.id, bool(current_user.is_admin))


@router.post("/studio/jobs")
async def create_job(file: UploadFile = File(...), current_user: User = Depends(_studio_user)):
    try:
        return start_job(file.filename, await file.read(), current_user.id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/studio/jobs/{job_id}/draft")
async def save_draft(job_id: str, current_user: User = Depends(_studio_user)):
    if _owned_job(job_id, current_user) is None:
        raise HTTPException(status_code=404, detail="Lesson not found")
    job = keep_draft(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Lesson not found")
    return job


@router.delete("/studio/jobs/{job_id}")
async def remove_draft(job_id: str, current_user: User = Depends(_studio_user)):
    if _owned_job(job_id, current_user) is None:
        raise HTTPException(status_code=404, detail="Lesson not found")
    try:
        deleted = delete_draft(job_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not deleted:
        raise HTTPException(status_code=404, detail="Lesson not found")
    return {"deleted": True}


@router.get("/studio/jobs/{job_id}")
async def read_job(job_id: str, current_user: User = Depends(_studio_user)):
    job = _owned_job(job_id, current_user)
    if job is None:
        raise HTTPException(status_code=404, detail="Lesson not found")
    return job


@router.post("/studio/jobs/{job_id}/again")
async def again(job_id: str, current_user: User = Depends(_studio_user)):
    if _owned_job(job_id, current_user) is None:
        raise HTTPException(status_code=404, detail="Lesson not found")
    try:
        job = retry_job(job_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if job is None:
        raise HTTPException(status_code=404, detail="Lesson not found")
    return job


class LessonIn(BaseModel):
    category_name: Optional[str] = None
    age_range: Optional[str] = None
    age_min: Optional[int] = None
    age_max: Optional[int] = None
    title: str
    overview: str
    thumbnail_prompt: str
    narration: str
    scene_prompts: list
    steps: list
    questions: list


class ApproveIn(BaseModel):
    category_id: int
    lesson: Optional[LessonIn] = None


class PartIn(BaseModel):
    part: str
    index: Optional[int] = None


@router.put("/studio/jobs/{job_id}/lesson")
async def save_lesson(job_id: str, data: LessonIn, current_user: User = Depends(_studio_user)):
    if _owned_job(job_id, current_user) is None:
        raise HTTPException(status_code=404, detail="Lesson not found")
    try:
        job = update_lesson(job_id, data.model_dump())
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if job is None:
        raise HTTPException(status_code=404, detail="Lesson not found")
    return job


@router.post("/studio/jobs/{job_id}/rewrite")
async def rewrite(job_id: str, data: PartIn, current_user: User = Depends(_studio_user)):
    if data.index is None:
        raise HTTPException(status_code=400, detail="Pick a step or question to rewrite")
    if _owned_job(job_id, current_user) is None:
        raise HTTPException(status_code=404, detail="Lesson not found")
    try:
        job = rewrite_part(job_id, data.part, data.index)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if job is None:
        raise HTTPException(status_code=404, detail="Lesson not found")
    return job


@router.post("/studio/jobs/{job_id}/media")
async def replace_job_media(
    job_id: str,
    part: str = Form(...),
    file: UploadFile = File(...),
    index: Optional[int] = Form(None),
    current_user: User = Depends(_studio_user),
):
    if _owned_job(job_id, current_user) is None:
        raise HTTPException(status_code=404, detail="Lesson not found")
    try:
        job = replace_media(job_id, part, index, file.filename, await file.read())
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if job is None:
        raise HTTPException(status_code=404, detail="Lesson not found")
    return job


@router.post("/studio/jobs/{job_id}/revise")
async def revise(job_id: str, data: PartIn, current_user: User = Depends(_studio_user)):
    if _owned_job(job_id, current_user) is None:
        raise HTTPException(status_code=404, detail="Lesson not found")
    try:
        job = revise_media(job_id, data.part, data.index)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if job is None:
        raise HTTPException(status_code=404, detail="Lesson not found")
    return job


@router.post("/studio/jobs/{job_id}/approve")
async def use_this(job_id: str, data: ApproveIn, current_user: User = Depends(_studio_user)):
    if _owned_job(job_id, current_user) is None:
        raise HTTPException(status_code=404, detail="Lesson not found")
    try:
        job = approve(job_id, data.category_id, data.lesson.model_dump() if data.lesson else None, current_user.id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if job is None:
        raise HTTPException(status_code=404, detail="Lesson not found")
    return {"skill_id": job["skill_id"], "status": job["status"]}


@router.get("/studio/media/{job_id}/{name}")
async def job_media(job_id: str, name: str, current_user: User = Depends(_studio_user)):
    if _owned_job(job_id, current_user) is None:
        raise HTTPException(status_code=404, detail="File not found")
    path = media_path(job_id, name)
    if path is None:
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(path)


class GameChatIn(BaseModel):
    game_slug: str


class GameChatMessageIn(BaseModel):
    text: str


class GamePublishIn(BaseModel):
    scope: str = "personal"


class GameFormIn(BaseModel):
    title: Optional[str] = None
    op: Optional[str] = None
    max: Optional[int] = None
    words: Optional[List[str]] = None
    family: Optional[str] = None
    theme: Optional[str] = None


def _owned_chat(chat_id: str, user: User):
    chat = get_chat(chat_id)
    if chat is None or not chat_owned_by(chat, user.id, bool(user.is_admin)):
        return None
    return chat


@router.get("/studio/games")
async def studio_games(current_user: User = Depends(_studio_user), db: Session = Depends(get_db)):
    return {
        "is_admin": bool(current_user.is_admin),
        "games": list_studio_games(db),
        "drafts": list_chats(current_user.id, bool(current_user.is_admin)),
        "chats": list_chats(current_user.id, bool(current_user.is_admin)),
        "published": list_published(db, current_user.id, bool(current_user.is_admin)),
        **studio_game_options(),
    }


@router.post("/studio/games/chats")
async def create_game_chat(data: GameChatIn, current_user: User = Depends(_studio_user)):
    try:
        return start_chat(data.game_slug, current_user.id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/studio/games/chats/{chat_id}")
async def read_game_chat(chat_id: str, current_user: User = Depends(_studio_user)):
    chat = _owned_chat(chat_id, current_user)
    if chat is None:
        raise HTTPException(status_code=404, detail="Chat not found")
    return _public(chat)


@router.post("/studio/games/chats/{chat_id}/message")
async def game_chat_message(chat_id: str, data: GameChatMessageIn, current_user: User = Depends(_studio_user)):
    if _owned_chat(chat_id, current_user) is None:
        raise HTTPException(status_code=404, detail="Chat not found")
    try:
        return reply_to_chat(chat_id, data.text, current_user.id, bool(current_user.is_admin))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/studio/games/chats/{chat_id}/publish")
async def publish_game_chat(chat_id: str, data: GamePublishIn, current_user: User = Depends(_studio_user)):
    if _owned_chat(chat_id, current_user) is None:
        raise HTTPException(status_code=404, detail="Chat not found")
    try:
        return publish_chat(chat_id, current_user.id, bool(current_user.is_admin), data.scope)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/studio/games/drafts")
async def create_game_draft(data: GameChatIn, current_user: User = Depends(_studio_user)):
    try:
        return start_chat(data.game_slug, current_user.id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/studio/games/drafts/{draft_id}")
async def read_game_draft(draft_id: str, current_user: User = Depends(_studio_user)):
    chat = _owned_chat(draft_id, current_user)
    if chat is None:
        raise HTTPException(status_code=404, detail="Draft not found")
    return _public(chat)


@router.put("/studio/games/drafts/{draft_id}")
async def save_game_draft(draft_id: str, data: GameFormIn, current_user: User = Depends(_studio_user)):
    if _owned_chat(draft_id, current_user) is None:
        raise HTTPException(status_code=404, detail="Draft not found")
    try:
        return save_form_draft(draft_id, data.model_dump())
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/studio/games/drafts/{draft_id}/publish")
async def publish_game_draft(draft_id: str, data: GamePublishIn, current_user: User = Depends(_studio_user)):
    if _owned_chat(draft_id, current_user) is None:
        raise HTTPException(status_code=404, detail="Draft not found")
    try:
        return publish_chat(draft_id, current_user.id, bool(current_user.is_admin), data.scope)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/studio/games/published/{published_id}")
async def read_published_game(published_id: str, current_user: User = Depends(_studio_user), db: Session = Depends(get_db)):
    packed = get_published(db, published_id, current_user.id, bool(current_user.is_admin))
    if packed is None:
        raise HTTPException(status_code=404, detail="Published game not found")
    return packed


@router.patch("/studio/games/published/{published_id}")
async def edit_published_game(
    published_id: str,
    data: GameFormIn,
    current_user: User = Depends(_studio_user),
    db: Session = Depends(get_db),
):
    try:
        return update_published(db, published_id, data.model_dump(), current_user.id, bool(current_user.is_admin))
    except ValueError as exc:
        status = 404 if str(exc) == "Published game not found" else 400
        raise HTTPException(status_code=status, detail=str(exc)) from exc


@router.delete("/studio/games/published/{published_id}")
async def remove_published_game(published_id: str, current_user: User = Depends(_studio_user), db: Session = Depends(get_db)):
    try:
        delete_published(db, published_id, current_user.id, bool(current_user.is_admin))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"deleted": True}
