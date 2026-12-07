from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from fastapi.responses import JSONResponse

from db.models import get_db, User, Skill, Step, ScheduleSkillChild, Feedback, FeedbackCategory
from schemas.learning import SkillCreate, SkillUpdate, StepCreate, StepUpdate, ScheduleCreate, ScheduleUpdate, FeedbackCreate
from utils.auth import get_current_user, get_admin_user
from utils.file_handler import get_file_url
from routers.child import require_verified, require_access, require_editor

router = APIRouter(prefix="/api/learning")


def skill_dict(skill: Skill, with_steps: bool = False):
    data = {
        "id": skill.id,
        "title": skill.title,
        "overview": skill.overview,
        "thumbnail_url": get_file_url(skill.thumbnail_url) if skill.thumbnail_url else None,
        "categories": skill.categories or [],
        "step_count": len(skill.steps),
        "game_type": skill.game.game_type.name if skill.game and skill.game.game_type else None,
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
        "video_url": get_file_url(step.video_url) if step.video_url else None,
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
    data: SkillCreate,
    current_user: User = Depends(get_admin_user),
    db: Session = Depends(get_db),
):
    if db.query(Skill).filter(Skill.title == data.title).first():
        raise HTTPException(status_code=400, detail="A skill with this title already exists")
    skill = Skill(
        title=data.title,
        overview=data.overview,
        thumbnail_url=data.thumbnail_url,
        categories=data.categories or [],
    )
    db.add(skill)
    try:
        db.commit()
        db.refresh(skill)
        return JSONResponse(skill_dict(skill), status_code=status.HTTP_201_CREATED)
    except Exception as e:
        db.rollback()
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
    data: SkillUpdate,
    current_user: User = Depends(get_admin_user),
    db: Session = Depends(get_db),
):
    skill = db.query(Skill).filter(Skill.id == skill_id).first()
    if not skill:
        raise HTTPException(status_code=404, detail="Skill not found")
    for field, value in data.dict(exclude_unset=True).items():
        setattr(skill, field, value)
    try:
        db.commit()
        db.refresh(skill)
        return skill_dict(skill, with_steps=True)
    except Exception as e:
        db.rollback()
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
    db.delete(skill)
    db.commit()
    return {"detail": "Skill deleted"}


@router.post("/skills/{skill_id}/steps")
async def create_step(
    skill_id: int,
    data: StepCreate,
    current_user: User = Depends(get_admin_user),
    db: Session = Depends(get_db),
):
    skill = db.query(Skill).filter(Skill.id == skill_id).first()
    if not skill:
        raise HTTPException(status_code=404, detail="Skill not found")
    step = Step(skill_id=skill.id, **data.dict())
    db.add(step)
    try:
        db.commit()
        db.refresh(step)
        return JSONResponse(step_dict(step), status_code=status.HTTP_201_CREATED)
    except Exception as e:
        db.rollback()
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
    data: StepUpdate,
    current_user: User = Depends(get_admin_user),
    db: Session = Depends(get_db),
):
    step = db.query(Step).filter(Step.id == step_id).first()
    if not step:
        raise HTTPException(status_code=404, detail="Step not found")
    for field, value in data.dict(exclude_unset=True).items():
        setattr(step, field, value)
    try:
        db.commit()
        db.refresh(step)
        return step_dict(step)
    except Exception as e:
        db.rollback()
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
    db.delete(step)
    db.commit()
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
    data: FeedbackCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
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
    item = Feedback(
        user_id=current_user.id,
        category=data.category,
        skill_id=data.skill_id,
        step_id=data.step_id,
        feedback=data.feedback,
        media_url=data.media_url,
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
        }, status_code=status.HTTP_201_CREATED)
    except Exception as e:
        db.rollback()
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
        "media_url": item.media_url,
    } for item in items]}
