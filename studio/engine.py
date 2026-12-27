import json
import os
import shutil
import threading
import time
import uuid
from io import BytesIO
from pathlib import Path

from openai import OpenAI
from PIL import Image

from db.models import Category, SessionLocal
from studio.lesson import GameKind, LessonDraft, QuestionDraft, StepDraft, normalize_lesson
from utils.age_ranges import age_range_list, range_for_key
from studio.media import _missing_env, higgsfield_image, higgsfield_video

ROOT = Path("studio_drafts")
ROOT.mkdir(exist_ok=True)
_LOCK = threading.Lock()
_ALLOWED = {".pdf", ".md", ".txt", ".markdown"}
_ACTIVE = {"reading", "writing", "drawing", "filming"}

_RULES = """You are writing one children's practice lesson from the uploaded source document.
Read the whole document. Use only facts that are in it. Do not invent a medical claim, a new character, or a new step.
Pick category_name exactly from the given category list.
Pick age_range exactly from the given age range list. Choose the band that fits the difficulty of the steps.

Lesson writing:
- title and overview should sound like a calm teacher talking to a parent
- steps should follow the teaching order in the document
- each step title is short; each step description tells the child what to do
- every question needs a short hint that helps without giving the answer away

Game:
- write 4 questions
- each question has its own question_type
- mix the types; do not make every question the same kind
- include at least one QUIZ question and one IMAGE_GUESS question
- use SPELLING only for a word or name the child should remember
- use DRAWING only for a letter, shape, or motion to copy
- QUIZ: question text and 4 text options, one correct, no picture
- IMAGE_GUESS: a picture, question text, and 4 text options, one correct
- options are always text; never put pictures on options
- SPELLING: answer is the word; letters include every letter plus a few extras
- DRAWING: answer is the letter or short word to trace, in teaching order
- do not set a type on the game; the game is only the set of questions

Narration:
- calm adult male voice, spoken to a child
- 40 to 60 words, short sentences
- name the character, the place, and the exact actions in order
- no extra facts

Visual bible, used for every picture and every video shot:
- first decide the main character's look and keep it identical every time: age, species or person, clothes, colors, hair or fur
- also keep the helper adult, if there is one, identical every time
- name the place, the key object, and the exact action
- say what each visible hand or paw is doing
- say where the light comes from
- one clear moment per prompt, with enough detail that an image or video model cannot invent the wrong action
- no text, letters, numbers, logos, watermarks, or borders
- no camera brand, no film stock, no empty style slogans

thumbnail_prompt: the lesson's main moment, using the visual bible.
Each step thumbnail_prompt: that step's exact action, same characters, same place.
Each IMAGE_GUESS image_prompt: the thing the child must recognize, same visual bible.
scene_prompts: three shots in story order, same characters, same place, each shot a different action from the lesson.
"""
_CLIENT = None


def _client() -> OpenAI:
    global _CLIENT
    if _CLIENT is None:
        _CLIENT = OpenAI()
    return _CLIENT


def _model() -> str:
    return (os.getenv("OPENAI_STUDIO_MODEL") or "gpt-6.2-sol").strip()


def _refusal(response) -> str:
    for item in response.output or []:
        for content in getattr(item, "content", None) or []:
            if getattr(content, "type", None) == "refusal":
                return getattr(content, "refusal", None) or "The model refused this lesson."
    return None


def _parse(text_format, instructions: str, user_input: str, effort: str = "medium"):
    response = _client().responses.parse(
        model=_model(),
        instructions=instructions,
        input=user_input,
        text_format=text_format,
        reasoning={"effort": effort},
        prompt_cache_key="little-lights-studio",
    )
    if response.output_parsed is None:
        raise RuntimeError(_refusal(response) or "The lesson draft came back empty. Try again.")
    return response.output_parsed


def extract_text(filename: str, raw: bytes) -> str:
    name = (filename or "").lower()
    suffix = Path(name).suffix
    if suffix not in _ALLOWED and raw[:4] != b"%PDF":
        raise ValueError("Upload a PDF, Markdown, or text file")
    if name.endswith(".pdf") or raw[:4] == b"%PDF":
        from pypdf import PdfReader
        from io import BytesIO
        reader = PdfReader(BytesIO(raw))
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
    else:
        text = raw.decode("utf-8", errors="ignore")
    text = " ".join(text.split())
    if len(text) < 40:
        raise ValueError("The file did not contain enough text to build a lesson")
    return text[:20000]


def _write(job_id: str, job: dict) -> None:
    folder = ROOT / job_id
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "job.json").write_text(json.dumps(job))


def _read(job_id: str) -> dict:
    path = ROOT / job_id / "job.json"
    if not path.exists():
        return None
    return json.loads(path.read_text())


def _save(job: dict) -> None:
    _write(job["id"], job)


def _alive(job_id: str) -> bool:
    job = _read(job_id)
    return bool(job) and not job.get("cancelled")


def _stopped(job_id: str):
    return lambda: not _alive(job_id)


def _update_alive(job_id: str, mutate) -> dict:
    with _LOCK:
        job = _read(job_id)
        if job is None or job.get("cancelled"):
            return None
        mutate(job)
        _save(job)
        return job


def public_job(job: dict) -> dict:
    media = dict(job.get("media") or {})
    folder = ROOT / job["id"]
    if not media.get("thumbnail") and (folder / "thumbnail.png").exists():
        media["thumbnail"] = "thumbnail.png"
    if not media.get("video") and (folder / "lesson.mp4").exists():
        media["video"] = "lesson.mp4"
    steps = dict(media.get("steps") or {})
    if folder.exists():
        for path in sorted(folder.glob("step-*.png")):
            steps.setdefault(path.stem.split("-", 1)[1], path.name)
    questions = dict(media.get("questions") or {})
    if folder.exists():
        for path in sorted(folder.glob("question-*.png")):
            questions.setdefault(path.stem.split("-", 1)[1], path.name)
    lesson = normalize_lesson(job.get("lesson")) if job.get("lesson") else None
    return {
        "id": job["id"],
        "status": job["status"],
        "error": job.get("error"),
        "source_name": job.get("source_name"),
        "lesson": lesson,
        "working": job.get("working"),
        "media": {
            "thumbnail": _media_url(job["id"], media.get("thumbnail")),
            "video": _media_url(job["id"], media.get("video")),
            "steps": {
                key: _media_url(job["id"], name)
                for key, name in steps.items()
            },
            "questions": {
                key: _media_url(job["id"], name)
                for key, name in questions.items()
            },
        },
        "skill_id": job.get("skill_id"),
        "user_id": job.get("user_id"),
        "categories": existing_categories(),
        "age_ranges": age_range_list(),
        "can_edit": bool(lesson) and job["status"] != "saved",
        "can_save": _lesson_complete(job) and not job.get("working") and job["status"] != "saved",
    }


def _lesson_complete(job: dict) -> bool:
    lesson = normalize_lesson(job.get("lesson") or {})
    media = job.get("media") or {}
    if not lesson or not media.get("thumbnail") or not media.get("video"):
        return False
    if len(media.get("steps") or {}) < len(lesson.get("steps") or []):
        return False
    pictures = media.get("questions") or {}
    for index, question in enumerate(lesson.get("questions") or []):
        if question.get("question_type") == GameKind.IMAGE_GUESS.value and str(index) not in pictures:
            return False
    return True


_CATEGORY_CACHE = {"at": 0.0, "rows": []}


def existing_categories() -> list:
    now = time.time()
    if _CATEGORY_CACHE["rows"] and now - _CATEGORY_CACHE["at"] < 30:
        return _CATEGORY_CACHE["rows"]
    db = SessionLocal()
    try:
        rows = db.query(Category).order_by(Category.name).all()
        packed = [{"id": row.id, "name": row.name} for row in rows]
        _CATEGORY_CACHE["at"] = now
        _CATEGORY_CACHE["rows"] = packed
        return packed
    finally:
        db.close()


def _media_url(job_id: str, name: str):
    if not name:
        return None
    path = ROOT / job_id / name
    stamp = int(path.stat().st_mtime) if path.exists() else 0
    return f"/studio/media/{job_id}/{name}?v={stamp}"


def start_job(filename: str, raw: bytes, user_id: int = None) -> dict:
    missing = _missing_env()
    if missing:
        raise RuntimeError("Missing " + ", ".join(missing))
    if not existing_categories():
        raise RuntimeError("Add a category in admin before building a lesson")
    text = extract_text(filename, raw)
    job_id = uuid.uuid4().hex
    job = {
        "id": job_id,
        "status": "reading",
        "error": None,
        "source_name": filename,
        "source_text": text,
        "locked_type": None,
        "lesson": None,
        "media": {},
        "skill_id": None,
        "working": None,
        "as_draft": True,
        "cancelled": False,
        "user_id": user_id,
    }
    with _LOCK:
        _write(job_id, job)
        threading.Thread(target=_run, args=(job_id,), daemon=True).start()
    return public_job(job)


def retry_job(job_id: str) -> dict:
    with _LOCK:
        job = _read(job_id)
        if job is None:
            return None
        if job["status"] == "saved":
            raise RuntimeError("This lesson is already saved")
        if job.get("working") or job["status"] in _ACTIVE:
            raise RuntimeError("This lesson is still being made")
        if job["status"] not in ("ready", "failed"):
            raise RuntimeError("This lesson is still being made")
        job["locked_type"] = None
        job["status"] = "writing"
        job["error"] = None
        job["skill_id"] = None
        job["lesson"] = None
        job["media"] = {}
        job["working"] = None
        _write(job_id, job)
        threading.Thread(target=_run, args=(job_id,), daemon=True).start()
        return public_job(job)


def get_job(job_id: str) -> dict:
    job = _read(job_id)
    return public_job(job) if job else None


def job_owned_by(job: dict, user_id: int, is_admin: bool = False) -> bool:
    if not job:
        return False
    owner = job.get("user_id")
    if owner is None:
        return bool(is_admin)
    return owner == user_id or bool(is_admin)


def list_jobs(user_id: int = None, is_admin: bool = False) -> list:
    rows = []
    for path in ROOT.glob("*/job.json"):
        job = json.loads(path.read_text())
        if job.get("status") == "saved" or not job.get("as_draft"):
            continue
        if user_id is not None and not job_owned_by(job, user_id, is_admin):
            continue
        lesson = job.get("lesson") or {}
        rows.append({
            "id": job["id"],
            "title": lesson.get("title") or job.get("source_name") or "Untitled lesson",
            "source_name": job.get("source_name"),
            "status": job.get("status"),
            "updated": path.stat().st_mtime,
        })
    rows.sort(key=lambda item: item["updated"], reverse=True)
    return rows[:20]


def keep_draft(job_id: str) -> dict:
    with _LOCK:
        job = _read(job_id)
        if job is None:
            return None
        if job["status"] == "saved":
            return public_job(job)
        job["as_draft"] = True
        _save(job)
        return public_job(job)


def delete_draft(job_id: str) -> bool:
    with _LOCK:
        job = _read(job_id)
        if job is None:
            return False
        if job["status"] == "saved":
            raise RuntimeError("A saved lesson cannot be deleted from drafts")
        job["cancelled"] = True
        job["status"] = "cancelled"
        job["working"] = None
        _save(job)
        folder = (ROOT / job_id).resolve()
        if ROOT.resolve() not in folder.parents:
            raise RuntimeError("Draft not found")
        shutil.rmtree(folder, ignore_errors=True)
        return True


def update_lesson(job_id: str, payload: dict) -> dict:
    with _LOCK:
        job = _read(job_id)
        if job is None:
            return None
        if job["status"] == "saved":
            raise RuntimeError("This lesson is already saved")
        if not job.get("lesson"):
            raise RuntimeError("The lesson text is not ready yet")
        current = dict(job["lesson"])
        incoming = dict(payload or {})
        incoming["category_name"] = incoming.get("category_name") or current.get("category_name") or ""
        incoming["age_range"] = incoming.get("age_range") or current.get("age_range") or ""
        incoming["age_min"] = incoming.get("age_min") if incoming.get("age_min") is not None else current.get("age_min")
        incoming["age_max"] = incoming.get("age_max") if incoming.get("age_max") is not None else current.get("age_max")
        lesson = LessonDraft.model_validate(normalize_lesson(incoming))
        job["lesson"] = lesson.model_dump(mode="json")
        _save(job)
        return public_job(job)


def rewrite_part(job_id: str, part: str, index: int) -> dict:
    with _LOCK:
        job = _read(job_id)
        if job is None:
            return None
        _require_editable(job)
        if job.get("working") or job["status"] in _ACTIVE:
            raise RuntimeError("Wait for the current change to finish")
        lesson = LessonDraft.model_validate(job["lesson"])
        source = job["source_text"]
    if part == "step":
        if index < 0 or index >= len(lesson.steps):
            raise RuntimeError("That step is not in this lesson")
        rewritten = _rewrite_step(source, lesson, index)
        lesson.steps[index] = rewritten
    elif part == "question":
        if index < 0 or index >= len(lesson.questions):
            raise RuntimeError("That question is not in this lesson")
        rewritten = _rewrite_question(source, lesson, index)
        lesson.questions[index] = rewritten
    else:
        raise RuntimeError("Rewrite a step or a question")
    with _LOCK:
        job = _read(job_id)
        if job is None:
            return None
        _require_editable(job)
        job["lesson"] = lesson.model_dump(mode="json")
        job["error"] = None
        _save(job)
        return public_job(job)


def revise_media(job_id: str, part: str, index: int = None) -> dict:
    with _LOCK:
        job = _read(job_id)
        if job is None:
            return None
        _require_editable(job)
        if job.get("working"):
            raise RuntimeError("Wait for the current redraw to finish")
        if job["status"] in _ACTIVE:
            raise RuntimeError("Wait until this lesson finishes generating")
        if job["status"] not in ("ready", "failed"):
            raise RuntimeError("This lesson cannot be redrawn yet")
        lesson = job.get("lesson")
        if not lesson:
            raise RuntimeError("The lesson text is not ready yet")
        media = job.get("media") or {}
        if part == "thumbnail":
            pass
        elif part == "video":
            if not media.get("thumbnail") or len(media.get("steps") or {}) < len(lesson["steps"]):
                raise RuntimeError("Wait until the pictures are ready before remaking the video")
        elif part == "step":
            if index is None or index < 0 or index >= len(lesson["steps"]):
                raise RuntimeError("That step is not in this lesson")
        elif part == "question":
            lesson = normalize_lesson(lesson)
            if index is None or index < 0 or index >= len(lesson["questions"]):
                raise RuntimeError("That question is not in this lesson")
            if lesson["questions"][index].get("question_type") != GameKind.IMAGE_GUESS.value:
                raise RuntimeError("Only a picture question has a picture")
        else:
            raise RuntimeError("Redraw the thumbnail, a step, a question picture, or the video")
        job["working"] = {"part": part, "index": index}
        job["error"] = None
        job["status"] = "filming" if part == "video" else "drawing"
        _save(job)
        threading.Thread(target=_revise, args=(job_id, part, index), daemon=True).start()
        return public_job(job)


def replace_media(job_id: str, part: str, index: int, filename: str, raw: bytes) -> dict:
    if not raw:
        raise RuntimeError("Choose a file to upload")
    with _LOCK:
        job = _read(job_id)
        if job is None:
            return None
        _require_editable(job)
        if job.get("working") or job["status"] in _ACTIVE:
            raise RuntimeError("Wait until this lesson finishes generating")
        lesson = normalize_lesson(job.get("lesson") or {})
        folder = ROOT / job_id
        media = job.get("media") or {"thumbnail": None, "video": None, "steps": {}, "questions": {}}
        if part == "video":
            if not (filename or "").lower().endswith(".mp4"):
                raise RuntimeError("Upload an MP4 video")
            dest = folder / "lesson.mp4"
            dest.write_bytes(raw)
            media["video"] = dest.name
        else:
            dest_name = _image_name(part, index, lesson)
            dest = folder / dest_name
            _save_png(raw, dest)
            if part == "thumbnail":
                media["thumbnail"] = dest.name
            elif part == "step":
                steps = dict(media.get("steps") or {})
                steps[str(index)] = dest.name
                media["steps"] = steps
            elif part == "question":
                questions = dict(media.get("questions") or {})
                questions[str(index)] = dest.name
                media["questions"] = questions
            else:
                raise RuntimeError("Replace the thumbnail, a step picture, a question picture, or the video")
        job["media"] = media
        job["error"] = None
        if _lesson_complete(job):
            job["status"] = "ready"
        _save(job)
        return public_job(job)


def _image_name(part: str, index: int, lesson: dict) -> str:
    if part == "thumbnail":
        return "thumbnail.png"
    if part == "step":
        if index is None or index < 0 or index >= len(lesson.get("steps") or []):
            raise RuntimeError("That step is not in this lesson")
        return f"step-{index}.png"
    if part == "question":
        if index is None or index < 0 or index >= len(lesson.get("questions") or []):
            raise RuntimeError("That question is not in this lesson")
        if (lesson.get("questions") or [])[index].get("question_type") != GameKind.IMAGE_GUESS.value:
            raise RuntimeError("Only a picture question has a picture")
        return f"question-{index}.png"
    raise RuntimeError("Replace the thumbnail, a step picture, a question picture, or the video")


def _save_png(raw: bytes, dest: Path) -> None:
    try:
        image = Image.open(BytesIO(raw))
        image.load()
    except Exception as exc:
        raise RuntimeError("Upload a PNG, JPG, or WEBP picture") from exc
    if image.mode not in ("RGB", "RGBA"):
        image = image.convert("RGB")
    image.save(dest, format="PNG")


def fail_interrupted_jobs() -> None:
    for path in ROOT.glob("*/job.json"):
        job = json.loads(path.read_text())
        if job.get("cancelled") or job.get("status") not in _ACTIVE:
            continue
        media = job.get("media") or {}
        lesson = job.get("lesson") or {}
        pictures_ready = bool(media.get("thumbnail")) and len(media.get("steps") or {}) >= len(lesson.get("steps") or [])
        if job.get("working") and pictures_ready:
            job["status"] = "ready" if media.get("video") else "failed"
            job["working"] = None
            job["error"] = "The server restarted during a redraw. The rest of the lesson is still here."
        elif pictures_ready and media.get("video"):
            job["status"] = "ready"
            job["working"] = None
            job["error"] = None
        else:
            job["status"] = "failed"
            job["working"] = None
            job["error"] = "The server restarted while this lesson was being made. You can remake only the missing piece, or rebuild the whole lesson."
        job["as_draft"] = True
        _write(job["id"], job)


def media_path(job_id: str, name: str) -> Path:
    path = (ROOT / job_id / name).resolve()
    if ROOT.resolve() not in path.parents:
        return None
    return path if path.exists() else None


def _require_editable(job: dict) -> None:
    if job["status"] == "saved":
        raise RuntimeError("This lesson is already saved")
    if not job.get("lesson"):
        raise RuntimeError("The lesson text is not ready yet")


def _run(job_id: str) -> None:
    try:
        job = _update_alive(job_id, lambda current: current.update({"status": "writing", "working": None}))
        if job is None:
            return
        source = job["source_text"]
        lesson = _write_lesson(source)
        if not _alive(job_id):
            return
        job = _update_alive(job_id, lambda current: current.update({
            "lesson": lesson.model_dump(mode="json"),
            "status": "drawing",
            "media": {"thumbnail": None, "video": None, "steps": {}, "questions": {}},
        }))
        if job is None:
            return
        folder = ROOT / job_id
        stop = _stopped(job_id)
        thumb = folder / "thumbnail.png"
        higgsfield_image(lesson.thumbnail_prompt, thumb, aspect_ratio="1:1", should_stop=stop)
        if _update_alive(job_id, lambda current: current["media"].__setitem__("thumbnail", thumb.name)) is None:
            return
        step_files = {}
        for index, step in enumerate(lesson.steps):
            if not _alive(job_id):
                return
            image = folder / f"step-{index}.png"
            higgsfield_image(step.thumbnail_prompt, image, aspect_ratio="1:1", should_stop=stop)
            step_files[str(index)] = image.name
            if _update_alive(job_id, lambda current, files=dict(step_files): current["media"].__setitem__("steps", files)) is None:
                return
        question_files = {}
        for index, question in enumerate(lesson.questions):
            if question.question_type != GameKind.IMAGE_GUESS:
                continue
            if not _alive(job_id):
                return
            image = folder / f"question-{index}.png"
            higgsfield_image(question.image_prompt, image, aspect_ratio="1:1", should_stop=stop)
            question_files[str(index)] = image.name
            if _update_alive(job_id, lambda current, files=dict(question_files): current["media"].__setitem__("questions", files)) is None:
                return
        job = _update_alive(job_id, lambda current: current.update({"status": "filming"}))
        if job is None:
            return
        current = LessonDraft.model_validate(job["lesson"]) if job.get("lesson") else lesson
        video = folder / "lesson.mp4"
        higgsfield_video(_video_prompt(current), video, _video_seconds(current.narration), should_stop=stop)
        _update_alive(job_id, lambda current: current.update({
            "media": {
                "thumbnail": thumb.name,
                "video": video.name,
                "steps": step_files,
                "questions": question_files,
            },
            "status": "ready",
            "error": None,
            "working": None,
        }))
    except Exception as exc:
        if not _alive(job_id):
            return
        _update_alive(job_id, lambda current: current.update({
            "status": "failed",
            "error": str(exc),
            "working": None,
        }))


def _revise(job_id: str, part: str, index: int) -> None:
    try:
        job = _read(job_id)
        if job is None or job.get("cancelled"):
            return
        lesson = LessonDraft.model_validate(job["lesson"])
        folder = ROOT / job_id
        stop = _stopped(job_id)
        if part == "thumbnail":
            dest = folder / "thumbnail.png"
            higgsfield_image(lesson.thumbnail_prompt, dest, aspect_ratio="1:1", should_stop=stop)
            filename = dest.name
        elif part == "step":
            dest = folder / f"step-{index}.png"
            higgsfield_image(lesson.steps[index].thumbnail_prompt, dest, aspect_ratio="1:1", should_stop=stop)
            filename = dest.name
        elif part == "question":
            dest = folder / f"question-{index}.png"
            higgsfield_image(lesson.questions[index].image_prompt, dest, aspect_ratio="1:1", should_stop=stop)
            filename = dest.name
        else:
            dest = folder / "lesson.mp4"
            higgsfield_video(_video_prompt(lesson), dest, _video_seconds(lesson.narration), should_stop=stop)
            filename = dest.name
        def finish(current):
            media = current.get("media") or {"thumbnail": None, "video": None, "steps": {}, "questions": {}}
            if part == "thumbnail":
                media["thumbnail"] = filename
            elif part == "video":
                media["video"] = filename
            elif part == "step":
                steps = dict(media.get("steps") or {})
                steps[str(index)] = filename
                media["steps"] = steps
            else:
                questions = dict(media.get("questions") or {})
                questions[str(index)] = filename
                media["questions"] = questions
            current["media"] = media
            current["working"] = None
            current["error"] = None
            pictures_ready = bool(media.get("thumbnail")) and len(media.get("steps") or {}) >= len(lesson.steps)
            current["status"] = "ready" if pictures_ready and media.get("video") else "failed"
            if current["status"] == "failed" and not media.get("video"):
                current["error"] = "The video is still missing. Remake only the video when you are ready."
        _update_alive(job_id, finish)
    except Exception as exc:
        if not _alive(job_id):
            return
        def fail(current):
            media = current.get("media") or {}
            lesson_data = current.get("lesson") or {}
            pictures_ready = bool(media.get("thumbnail")) and len(media.get("steps") or {}) >= len(lesson_data.get("steps") or [])
            current["working"] = None
            current["error"] = str(exc)
            current["status"] = "ready" if pictures_ready and media.get("video") else "failed"
        _update_alive(job_id, fail)


def _video_seconds(narration: str) -> int:
    words = max(len((narration or "").split()), 1)
    return min(30, max(8, round(words / 2.2) + 2))


def _video_prompt(lesson: LessonDraft) -> str:
    shots = " Then ".join(prompt.rstrip(".") + "." for prompt in lesson.scene_prompts)
    return (
        f"{shots} "
        f'A calm adult man says slowly, word for word: "{lesson.narration}" '
        "Audio: his voice clear and close, quiet room sound under it. No music. No subtitles. No on-screen text."
    )


def _write_lesson(source: str) -> LessonDraft:
    categories = existing_categories()
    names = ", ".join(item["name"] for item in categories)
    ages = ", ".join(item["key"] for item in age_range_list())
    lesson = _parse(
        LessonDraft,
        _RULES + f" Existing categories: {names}. Age ranges: {ages}.",
        source,
    )
    if len({question.question_type for question in lesson.questions}) < 2:
        lesson = _parse(
            LessonDraft,
            _RULES + f" Existing categories: {names}. Age ranges: {ages}. The last draft used only one question type. Mix at least one QUIZ question and one IMAGE_GUESS question.",
            source,
        )
    allowed = {item["name"].lower(): item["name"] for item in categories}
    lesson.category_name = allowed.get((lesson.category_name or "").strip().lower(), "")
    chosen = range_for_key(lesson.age_range)
    if chosen is None:
        lesson.age_range = "3-7"
        lesson.age_min = 3
        lesson.age_max = 7
    else:
        lesson.age_min = chosen["age_min"]
        lesson.age_max = chosen["age_max"]
    return lesson


def _rewrite_step(source: str, lesson: LessonDraft, index: int) -> StepDraft:
    step = _parse(
        StepDraft,
        "Rewrite only this one children's practice step. Keep the same teaching point. "
        "Use simple words for a child. The thumbnail prompt must describe the same characters, place, action, hands, and light, with no text.",
        (
            f"Source document:\n{source}\n\n"
            f"Full lesson title: {lesson.title}\n"
            f"Current step:\n{lesson.steps[index].model_dump_json()}"
        ),
        effort="low",
    )
    if not (step.thumbnail_prompt or "").strip():
        raise RuntimeError("The rewritten step came back empty. Try again.")
    return step


def _rewrite_question(source: str, lesson: LessonDraft, index: int) -> QuestionDraft:
    question = _parse(
        QuestionDraft,
        f"Rewrite only this one {lesson.questions[index].question_type.value} question for a children's practice game. "
        "Keep the same question_type and the same teaching point. "
        "Quiz and image guess: exactly 4 text options and one correct. Options never have pictures. "
        "Write a short hint that helps without giving the answer away. "
        "A picture question also needs a detailed picture prompt with the same characters and no text. "
        "Spelling: answer is the word, letters include every letter plus a few extras. "
        "Drawing: answer is the letter or short word to trace.",
        (
            f"Source document:\n{source}\n\n"
            f"Full lesson title: {lesson.title}\n"
            f"Current question:\n{lesson.questions[index].model_dump_json()}"
        ),
        effort="low",
    )
    question.question_type = lesson.questions[index].question_type
    checked = lesson.model_copy(deep=True)
    checked.questions[index] = question
    LessonDraft.model_validate(checked.model_dump())
    return question
