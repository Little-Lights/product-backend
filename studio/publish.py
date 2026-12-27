from pathlib import Path

from db.models import Category, Game, GameOption, GameQuestion, GameType, SessionLocal, Skill, Step
from studio.engine import ROOT, _lesson_complete, _read, _write, update_lesson
from studio.lesson import normalize_lesson
from utils.age_ranges import ages_from_key, range_for_key
from utils.s3_handler import R2_ENABLED, upload_local_file_to_s3


def _store(path: Path, kind: str) -> str:
    if not path.exists():
        raise RuntimeError(f"Missing media file: {path.name}")
    if not R2_ENABLED:
        raise RuntimeError("R2 is not configured, so this lesson cannot be saved")
    directory = "videos" if kind == "video" else "images"
    key = upload_local_file_to_s3(str(path), directory, compress=False)
    if not key or key == str(path) or Path(key).is_absolute() or key.startswith("media/") or key.startswith("studio_drafts/"):
        raise RuntimeError("Could not upload media to R2")
    return key


def approve(job_id: str, category_id: int, lesson_payload: dict = None, user_id: int = None) -> dict:
    if lesson_payload:
        update_lesson(job_id, lesson_payload)
    job = _read(job_id)
    if job is None:
        return None
    if job["status"] == "saved":
        return job
    if job.get("working"):
        raise RuntimeError("Wait for the current redraw to finish")
    if not _lesson_complete(job):
        raise RuntimeError("The lesson is not ready to save")
    lesson = normalize_lesson(job["lesson"])
    folder = ROOT / job_id
    thumbnail_url = _store(folder / job["media"]["thumbnail"], "image")
    video_url = _store(folder / job["media"]["video"], "video")
    step_pictures = job["media"].get("steps") or {}
    step_urls = []
    for index, step in enumerate(lesson["steps"]):
        filename = step_pictures.get(str(index))
        if not filename:
            raise RuntimeError("Each step needs a generated picture")
        step_urls.append(_store(folder / filename, "image"))
    pictures = job["media"].get("questions") or {}
    question_urls = []
    for index, question in enumerate(lesson["questions"]):
        filename = pictures.get(str(index))
        question_urls.append(_store(folder / filename, "image") if filename else None)
    db = SessionLocal()
    try:
        if db.query(Skill).filter(Skill.title == lesson["title"]).first():
            raise RuntimeError("A skill with this title already exists")
        category = db.query(Category).filter(Category.id == category_id).first()
        if category is None:
            raise RuntimeError("Pick an existing category")
        chosen = range_for_key(lesson.get("age_range"))
        if chosen is None:
            raise RuntimeError("Pick an age range")
        age_min, age_max = ages_from_key(chosen["key"])
        skill = Skill(
            category_id=category.id,
            title=lesson["title"],
            overview=lesson["overview"],
            thumbnail_url=thumbnail_url,
            video_url=video_url,
            categories=[],
            category_ids=[category.id],
            age_min=age_min,
            age_max=age_max,
            created_by=user_id,
        )
        db.add(skill)
        db.flush()
        for index, step in enumerate(lesson["steps"]):
            db.add(Step(
                skill_id=skill.id,
                title=step["title"],
                description=step["description"],
                thumbnail_url=step_urls[index],
            ))
        game = Game(skill_id=skill.id)
        db.add(game)
        db.flush()
        for index, question in enumerate(lesson["questions"]):
            question_type = GameType[question["question_type"]]
            choice = question_type in (GameType.QUIZ, GameType.IMAGE_GUESS)
            image_url = question_urls[index] if question_type == GameType.IMAGE_GUESS else None
            if question_type == GameType.IMAGE_GUESS and not image_url:
                raise RuntimeError("Each picture question needs a generated picture")
            row = GameQuestion(
                game_id=game.id,
                question_type=question_type,
                text=question["text"],
                hint=question.get("hint"),
                answer=None if choice else question.get("answer"),
                letters=question.get("letters") if question_type == GameType.SPELLING else None,
                image_url=image_url,
            )
            db.add(row)
            db.flush()
            if choice:
                for option in question.get("options") or []:
                    db.add(GameOption(
                        question_id=row.id,
                        text=option["text"],
                        is_correct=bool(option["is_correct"]),
                    ))
        db.commit()
        job["status"] = "saved"
        job["skill_id"] = skill.id
        _write(job_id, job)
        return job
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
