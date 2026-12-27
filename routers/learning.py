from fastapi import APIRouter, Depends, HTTPException, status, UploadFile, File, Form
from sqlalchemy.orm import Session
from fastapi.responses import JSONResponse
import json

from db.models import get_db, User, Category, Skill, Step, ScheduleSkillChild, Feedback, FeedbackCategory
from schemas.learning import SkillCreate, StepCreate, ScheduleCreate, ScheduleUpdate, FeedbackCreate
from utils.auth import get_current_user, get_admin_user
from utils.file_handler import get_file_url, save_image, save_video, save_attachment, delete_file
from routers.child import require_verified, require_access, require_editor
from utils.notify import notify_circle, safe_notify
from utils.age_ranges import closest_range, key_for_ages, range_for_key

router = APIRouter(prefix="/api/learning")


async def save_feedback_media(upload: UploadFile):
    content_type = upload.content_type or ""
    if content_type.startswith("video"):
        return await save_video(upload)
    if content_type.startswith("image"):
        return await save_image(upload)
    return await save_attachment(upload)


def skill_dict(skill: Skill, with_steps: bool = False):
    data = {
        "id": skill.id,
        "title": skill.title,
        "overview": skill.overview,
        "category_id": skill.category_id,
        "thumbnail_url": get_file_url(skill.thumbnail_url) if skill.thumbnail_url else None,
        "video_url": get_file_url(skill.video_url) if skill.video_url else None,
        "categories": skill.categories or [],
        "age_min": skill.age_min,
        "age_max": skill.age_max,
        "age_range": key_for_ages(skill.age_min, skill.age_max),
        "created_by": skill.created_by,
        "step_count": len(skill.steps),
        "has_game": skill.game is not None,
    }
    if with_steps:
        data["steps"] = [step_dict(step) for step in skill.steps]
    return data


def step_dict(step: Step):
    return {
        "id": step.id,
        "skill_id": step.skill_id,
        "title": step.title,
        "description": step.description,
        "thumbnail_url": get_file_url(step.thumbnail_url) if step.thumbnail_url else None,
        "categories": step.categories or [],
        "likes": step.likes,
        "views": step.views,
    }


def schedule_dict(item: ScheduleSkillChild):
    return {
        "id": item.id,
        "user_id": item.user_id,
        "child_id": item.child_id,
        "skill_id": item.skill_id,
        "skill_title": item.skill.title if item.skill else None,
        "days": item.days or [],
        "time_of_day": item.time_of_day.name if item.time_of_day else None,
    }


def category_dict(category: Category, with_skills: bool = False):
    data = {
        "id": category.id,
        "name": category.name,
        "description": category.description,
        "thumbnail_url": get_file_url(category.thumbnail_url) if category.thumbnail_url else None,
        "skill_count": len(category.skills),
    }
    if with_skills:
        data["skills"] = [skill_dict(skill) for skill in category.skills]
    return data


@router.get("/categories")
async def list_categories(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    categories = db.query(Category).order_by(Category.name).all()
    authored = db.query(Skill).filter(Skill.created_by == current_user.id).count()
    rows = [{
        "id": -1,
        "name": "Authored Lessons",
        "description": "Lessons you made in the studio.",
        "thumbnail_url": None,
        "skill_count": authored,
    }]
    rows.extend(category_dict(category) for category in categories)
    return {"categories": rows}


@router.get("/categories/{category_id}")
async def get_category(
    category_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    category = db.query(Category).filter(Category.id == category_id).first()
    if not category:
        raise HTTPException(status_code=404, detail="Category not found")
    return category_dict(category, with_skills=True)


@router.get("/skills")
async def list_skills(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    skills = db.query(Skill).order_by(Skill.title).all()
    return {"skills": [skill_dict(skill) for skill in skills]}


@router.post("/skills")
async def create_skill(
    category_id: int = Form(...),
    title: str = Form(...),
    overview: str = Form(...),
    categories: str = Form(None),
    thumbnail_file: UploadFile = File(None),
    video_file: UploadFile = File(None),
    age_min: int = Form(None),
    age_max: int = Form(None),
    age_range: str = Form(None),
    current_user: User = Depends(get_admin_user),
    db: Session = Depends(get_db),
):
    parsed_categories = None
    if categories:
        try:
            parsed_categories = json.loads(categories)
        except json.JSONDecodeError:
            raise HTTPException(status_code=400, detail="Invalid categories JSON")
    try:
        data = SkillCreate(
            category_id=category_id,
            title=title,
            overview=overview,
            categories=parsed_categories,
            age_min=age_min,
            age_max=age_max,
            age_range=age_range,
        )
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Validation error: {str(e)}")

    if db.query(Skill).filter(Skill.title == data.title).first():
        raise HTTPException(status_code=400, detail="A skill with this title already exists")
    category = db.query(Category).filter(Category.id == data.category_id).first()
    if not category:
        raise HTTPException(status_code=404, detail="Category not found")

    thumbnail_url = await save_image(thumbnail_file) if thumbnail_file else None
    video_url = await save_video(video_file) if video_file else None
    chosen = range_for_key(data.age_range) or (
        closest_range(data.age_min, data.age_max) if data.age_min is not None and data.age_max is not None else None
    )
    skill = Skill(
        category_id=category.id,
        title=data.title,
        overview=data.overview,
        thumbnail_url=thumbnail_url,
        video_url=video_url,
        categories=data.categories or [],
        age_min=chosen["age_min"] if chosen else None,
        age_max=chosen["age_max"] if chosen else None,
    )
    db.add(skill)
    try:
        db.commit()
        db.refresh(skill)
        return JSONResponse(skill_dict(skill), status_code=status.HTTP_201_CREATED)
    except Exception as e:
        db.rollback()
        if thumbnail_url:
            delete_file(thumbnail_url)
        if video_url:
            delete_file(video_url)
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/skills/{skill_id}")
async def get_skill(
    skill_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    skill = db.query(Skill).filter(Skill.id == skill_id).first()
    if not skill:
        raise HTTPException(status_code=404, detail="Skill not found")
    return skill_dict(skill, with_steps=True)


@router.patch("/skills/{skill_id}")
async def update_skill(
    skill_id: int,
    category_id: int = Form(None),
    title: str = Form(None),
    overview: str = Form(None),
    categories: str = Form(None),
    thumbnail_file: UploadFile = File(None),
    video_file: UploadFile = File(None),
    age_min: int = Form(None),
    age_max: int = Form(None),
    age_range: str = Form(None),
    current_user: User = Depends(get_admin_user),
    db: Session = Depends(get_db),
):
    skill = db.query(Skill).filter(Skill.id == skill_id).first()
    if not skill:
        raise HTTPException(status_code=404, detail="Skill not found")

    updates = {}
    if category_id is not None:
        if not db.query(Category).filter(Category.id == category_id).first():
            raise HTTPException(status_code=404, detail="Category not found")
        updates["category_id"] = category_id
    if title is not None:
        updates["title"] = title
    if overview is not None:
        updates["overview"] = overview
    if categories is not None:
        try:
            updates["categories"] = json.loads(categories)
        except json.JSONDecodeError:
            raise HTTPException(status_code=400, detail="Invalid categories JSON")
    if age_range is not None or age_min is not None or age_max is not None:
        chosen = range_for_key(age_range) or closest_range(age_min, age_max)
        updates["age_min"] = chosen["age_min"]
        updates["age_max"] = chosen["age_max"]

    old_thumbnail = None
    old_video = None
    if thumbnail_file:
        old_thumbnail = skill.thumbnail_url
        updates["thumbnail_url"] = await save_image(thumbnail_file)
    if video_file:
        old_video = skill.video_url
        updates["video_url"] = await save_video(video_file)

    if not updates:
        raise HTTPException(status_code=400, detail="No valid fields to update")

    for field, value in updates.items():
        setattr(skill, field, value)
    try:
        db.commit()
        db.refresh(skill)
        if old_thumbnail and thumbnail_file:
            delete_file(old_thumbnail)
        if old_video and video_file:
            delete_file(old_video)
        return skill_dict(skill, with_steps=True)
    except Exception as e:
        db.rollback()
        if thumbnail_file and updates.get("thumbnail_url"):
            delete_file(updates["thumbnail_url"])
        if video_file and updates.get("video_url"):
            delete_file(updates["video_url"])
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/skills/{skill_id}")
async def delete_skill(
    skill_id: int,
    current_user: User = Depends(get_admin_user),
    db: Session = Depends(get_db),
):
    skill = db.query(Skill).filter(Skill.id == skill_id).first()
    if not skill:
        raise HTTPException(status_code=404, detail="Skill not found")
    video_url = skill.video_url
    thumbnail_url = skill.thumbnail_url
    step_thumbnails = [step.thumbnail_url for step in skill.steps if step.thumbnail_url]
    db.delete(skill)
    db.commit()
    if thumbnail_url:
        delete_file(thumbnail_url)
    if video_url:
        delete_file(video_url)
    for path in step_thumbnails:
        delete_file(path)
    return {"detail": "Skill deleted"}


@router.post("/skills/{skill_id}/steps")
async def create_step(
    skill_id: int,
    title: str = Form(None),
    description: str = Form(None),
    categories: str = Form(None),
    thumbnail_file: UploadFile = File(None),
    current_user: User = Depends(get_admin_user),
    db: Session = Depends(get_db),
):
    skill = db.query(Skill).filter(Skill.id == skill_id).first()
    if not skill:
        raise HTTPException(status_code=404, detail="Skill not found")
    parsed_categories = None
    if categories:
        try:
            parsed_categories = json.loads(categories)
        except json.JSONDecodeError:
            raise HTTPException(status_code=400, detail="Invalid categories JSON")
    try:
        data = StepCreate(title=title, description=description, categories=parsed_categories)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Validation error: {str(e)}")
    thumbnail_url = await save_image(thumbnail_file) if thumbnail_file else None
    step = Step(
        skill_id=skill.id,
        title=data.title,
        description=data.description,
        thumbnail_url=thumbnail_url,
        categories=data.categories,
    )
    db.add(step)
    try:
        db.commit()
        db.refresh(step)
        return JSONResponse(step_dict(step), status_code=status.HTTP_201_CREATED)
    except Exception as e:
        db.rollback()
        if thumbnail_url:
            delete_file(thumbnail_url)
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/steps/{step_id}")
async def get_step(
    step_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    step = db.query(Step).filter(Step.id == step_id).first()
    if not step:
        raise HTTPException(status_code=404, detail="Step not found")
    step.views = (step.views or 0) + 1
    db.commit()
    db.refresh(step)
    return step_dict(step)


@router.patch("/steps/{step_id}")
async def update_step(
    step_id: int,
    title: str = Form(None),
    description: str = Form(None),
    categories: str = Form(None),
    thumbnail_file: UploadFile = File(None),
    current_user: User = Depends(get_admin_user),
    db: Session = Depends(get_db),
):
    step = db.query(Step).filter(Step.id == step_id).first()
    if not step:
        raise HTTPException(status_code=404, detail="Step not found")
    updates = {}
    if title is not None:
        updates["title"] = title
    if description is not None:
        updates["description"] = description
    if categories is not None:
        try:
            updates["categories"] = json.loads(categories)
        except json.JSONDecodeError:
            raise HTTPException(status_code=400, detail="Invalid categories JSON")
    old_thumbnail = None
    if thumbnail_file:
        old_thumbnail = step.thumbnail_url
        updates["thumbnail_url"] = await save_image(thumbnail_file)
    if not updates:
        raise HTTPException(status_code=400, detail="No valid fields to update")
    for field, value in updates.items():
        setattr(step, field, value)
    try:
        db.commit()
        db.refresh(step)
        if old_thumbnail and thumbnail_file:
            delete_file(old_thumbnail)
        return step_dict(step)
    except Exception as e:
        db.rollback()
        if thumbnail_file and updates.get("thumbnail_url"):
            delete_file(updates["thumbnail_url"])
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/steps/{step_id}")
async def delete_step(
    step_id: int,
    current_user: User = Depends(get_admin_user),
    db: Session = Depends(get_db),
):
    step = db.query(Step).filter(Step.id == step_id).first()
    if not step:
        raise HTTPException(status_code=404, detail="Step not found")
    thumbnail_url = step.thumbnail_url
    db.delete(step)
    db.commit()
    if thumbnail_url:
        delete_file(thumbnail_url)
    return {"detail": "Step deleted"}


@router.get("/children/{child_id}/schedule")
async def list_schedule(
    child_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    from db.models import Child
    child = db.query(Child).filter(Child.id == child_id).first()
    if not child:
        raise HTTPException(status_code=404, detail="Child not found")
    require_access(db, current_user, child)
    items = db.query(ScheduleSkillChild).filter(ScheduleSkillChild.child_id == child.id).all()
    return {"schedule": [schedule_dict(item) for item in items]}


@router.post("/schedule")
async def create_schedule(
    data: ScheduleCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    from db.models import Child
    child = db.query(Child).filter(Child.id == data.child_id).first()
    if not child:
        raise HTTPException(status_code=404, detail="Child not found")
    require_editor(db, current_user, child)
    skill = db.query(Skill).filter(Skill.id == data.skill_id).first()
    if not skill:
        raise HTTPException(status_code=404, detail="Skill not found")
    existing = db.query(ScheduleSkillChild).filter(
        ScheduleSkillChild.child_id == child.id,
        ScheduleSkillChild.skill_id == skill.id,
    ).first()
    if existing:
        raise HTTPException(status_code=400, detail="This skill is already on the child's week")
    item = ScheduleSkillChild(
        user_id=current_user.id,
        child_id=child.id,
        skill_id=skill.id,
        days=data.days,
        time_of_day=data.time_of_day,
    )
    db.add(item)
    try:
        db.commit()
        db.refresh(item)
        safe_notify(
            notify_circle,
            db,
            child,
            skip_id=current_user.id,
            category="learning",
            kind="lesson_scheduled",
            title="Lesson added",
            body=skill.title,
            href=f"/learn/lesson/{skill.id}",
            actor_id=current_user.id,
            data={"skill_id": skill.id, "schedule_id": item.id},
        )
        return JSONResponse(schedule_dict(item), status_code=status.HTTP_201_CREATED)
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))


@router.patch("/schedule/{schedule_id}")
async def update_schedule(
    schedule_id: int,
    data: ScheduleUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    item = db.query(ScheduleSkillChild).filter(ScheduleSkillChild.id == schedule_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Schedule not found")
    require_editor(db, current_user, item.child)
    updates = data.dict(exclude_unset=True)
    if not updates:
        raise HTTPException(status_code=400, detail="No valid fields to update")
    for field, value in updates.items():
        setattr(item, field, value)
    db.commit()
    db.refresh(item)
    return schedule_dict(item)


@router.delete("/schedule/{schedule_id}")
async def delete_schedule(
    schedule_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    item = db.query(ScheduleSkillChild).filter(ScheduleSkillChild.id == schedule_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Schedule not found")
    require_editor(db, current_user, item.child)
    db.delete(item)
    db.commit()
    return {"detail": "Schedule removed"}


@router.post("/feedback")
async def create_feedback(
    category: str = Form(...),
    feedback: str = Form(...),
    skill_id: int = Form(None),
    step_id: int = Form(None),
    media_file: UploadFile = File(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    try:
        data = FeedbackCreate(
            category=category,
            feedback=feedback,
            skill_id=skill_id,
            step_id=step_id,
        )
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Validation error: {str(e)}")
    if data.category == FeedbackCategory.COURSE_REQUEST and (data.skill_id or data.step_id):
        raise HTTPException(status_code=400, detail="A course request does not take a skill or a step")
    if data.category == FeedbackCategory.REPORT and not data.skill_id:
        raise HTTPException(status_code=400, detail="A report needs a skill")
    if data.skill_id and not db.query(Skill).filter(Skill.id == data.skill_id).first():
        raise HTTPException(status_code=404, detail="Skill not found")
    if data.step_id:
        step = db.query(Step).filter(Step.id == data.step_id).first()
        if not step or (data.skill_id and step.skill_id != data.skill_id):
            raise HTTPException(status_code=400, detail="Step does not belong to this skill")
    media_url = await save_feedback_media(media_file) if media_file else None
    item = Feedback(
        user_id=current_user.id,
        category=data.category,
        skill_id=data.skill_id,
        step_id=data.step_id,
        feedback=data.feedback,
        media_url=media_url,
    )
    db.add(item)
    try:
        db.commit()
        db.refresh(item)
        return JSONResponse({
            "id": item.id,
            "category": item.category.name,
            "skill_id": item.skill_id,
            "step_id": item.step_id,
            "feedback": item.feedback,
            "media_url": get_file_url(item.media_url) if item.media_url else None,
        }, status_code=status.HTTP_201_CREATED)
    except Exception as e:
        db.rollback()
        if media_url:
            delete_file(media_url)
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/feedback")
async def list_feedback(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    items = db.query(Feedback).filter(Feedback.user_id == current_user.id).order_by(Feedback.id.desc()).all()
    return {"feedback": [{
        "id": item.id,
        "category": item.category.name if item.category else None,
        "skill_id": item.skill_id,
        "step_id": item.step_id,
        "feedback": item.feedback,
        "media_url": get_file_url(item.media_url) if item.media_url else None,
    } for item in items]}
