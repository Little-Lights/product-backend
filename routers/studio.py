from pathlib import Path
from typing import Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel

from studio.engine import delete_draft, get_job, keep_draft, list_jobs, media_path, replace_media, retry_job, revise_media, rewrite_part, start_job, update_lesson
from studio.publish import approve

router = APIRouter()


def _page() -> str:
    return (Path(__file__).resolve().parent.parent / "studio" / "page.html").read_text()


@router.get("/studio")
async def studio_page():
    return HTMLResponse(_page())


@router.get("/studio/jobs")
async def read_jobs():
    return list_jobs()


@router.post("/studio/jobs")
async def create_job(file: UploadFile = File(...)):
    try:
        return start_job(file.filename, await file.read())
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/studio/jobs/{job_id}/draft")
async def save_draft(job_id: str):
    job = keep_draft(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Lesson not found")
    return job


@router.delete("/studio/jobs/{job_id}")
async def remove_draft(job_id: str):
    try:
        deleted = delete_draft(job_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not deleted:
        raise HTTPException(status_code=404, detail="Lesson not found")
    return {"deleted": True}


@router.get("/studio/jobs/{job_id}")
async def read_job(job_id: str):
    job = get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Lesson not found")
    return job


@router.post("/studio/jobs/{job_id}/again")
async def again(job_id: str):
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
async def save_lesson(job_id: str, data: LessonIn):
    try:
        job = update_lesson(job_id, data.model_dump())
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if job is None:
        raise HTTPException(status_code=404, detail="Lesson not found")
    return job


@router.post("/studio/jobs/{job_id}/rewrite")
async def rewrite(job_id: str, data: PartIn):
    if data.index is None:
        raise HTTPException(status_code=400, detail="Pick a step or question to rewrite")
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
):
    try:
        job = replace_media(job_id, part, index, file.filename, await file.read())
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if job is None:
        raise HTTPException(status_code=404, detail="Lesson not found")
    return job


@router.post("/studio/jobs/{job_id}/revise")
async def revise(job_id: str, data: PartIn):
    try:
        job = revise_media(job_id, data.part, data.index)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if job is None:
        raise HTTPException(status_code=404, detail="Lesson not found")
    return job


@router.post("/studio/jobs/{job_id}/approve")
async def use_this(job_id: str, data: ApproveIn):
    try:
        job = approve(job_id, data.category_id, data.lesson.model_dump() if data.lesson else None)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if job is None:
        raise HTTPException(status_code=404, detail="Lesson not found")
    return {"skill_id": job["skill_id"], "status": job["status"]}


@router.get("/studio/media/{job_id}/{name}")
async def job_media(job_id: str, name: str):
    path = media_path(job_id, name)
    if path is None:
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(path)
