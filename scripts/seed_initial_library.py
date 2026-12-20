"""Load scripts/data/initial_library.json into the local module-1 database.

    python scripts/seed_initial_library.py --dry-run
    python scripts/seed_initial_library.py

Uses the app's models and DATABASE_URL. Refuses any database other than
littlelights_m1 on localhost. Categories are matched by name and lessons by
title. An existing row is left as it is, so a second run adds nothing.

Mapping (JSON key -> table.column). Keys with no column are not stored.

    categories[].name            -> categories.name
    categories[].description     -> categories.description
    categories[].area            -> (no column)
    categories[].thumbnail       -> categories.thumbnail_url left empty
    lessons[].title              -> skills.title
    lessons[].overview           -> skills.overview
    lessons[].area               -> (no column)
    (parent category)            -> skills.category_id
    (that category id)           -> skills.category_ids   JSON list [category id]
    (admin create leaves this [])-> skills.categories     []
    lessons[].minutes_draft_only -> (no column)
    lessons[].ages_draft_only    -> (no column)
    lessons[].thumbnail          -> skills.thumbnail_url left empty
    steps[].order                -> insert sequence only (steps has no order column)
    steps[].title                -> steps.title
    steps[].description          -> steps.description
    steps[].thumbnail            -> steps.thumbnail_url left empty
    game.type                    -> game_questions.question_type  QUIZ / SPELLING / IMAGE_GUESS
    questions[].prompt           -> game_questions.text
    questions[].hint             -> game_questions.hint
    questions[].answer           -> game_questions.answer (SPELLING only)
    questions[].letters          -> game_questions.letters JSON list of strings
    questions[].correct          -> game_options.is_correct on the matching option
    questions[].options[]        -> game_options.text     (QUIZ and IMAGE_GUESS)
    (no image in the file)       -> game_questions.image_url left empty

There is no published flag. POST /api/learning/skills inserts a skill row and
the library returns every skill, so a new row is visible the same way.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from typing import Any

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from dotenv import load_dotenv  # noqa: E402
from sqlalchemy.engine.url import make_url  # noqa: E402

load_dotenv(os.path.join(ROOT, ".env"))

DATA_PATH = os.path.join(ROOT, "scripts", "data", "initial_library.json")
ALLOWED_HOSTS = {"localhost", "127.0.0.1"}
ALLOWED_DATABASE = "littlelights_m1"


def public_error(exc: BaseException) -> str:
    text = f"{type(exc).__name__}: {exc}"
    text = re.sub(r"[a-zA-Z][a-zA-Z0-9+.-]*://\S+", "***", text)
    return text


def assert_local_database() -> None:
    raw = os.environ.get("DATABASE_URL", "")
    if not raw:
        raise SystemExit("Refusing to run. DATABASE_URL is not set.")
    url = make_url(raw)
    host = (url.host or "").lower()
    name = url.database or ""
    if host not in ALLOWED_HOSTS or name != ALLOWED_DATABASE:
        raise SystemExit(
            f"Refusing to run. host={host or '(none)'} database={name or '(none)'}. "
            "Only localhost littlelights_m1 is allowed."
        )
    if "render.com" in host or name in {"littlelights", "test.db"}:
        raise SystemExit(f"Refusing to run. host={host} database={name}.")
    print(f"database host={host} name={name}")


def load_library() -> dict[str, Any]:
    with open(DATA_PATH, encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict) or not isinstance(data.get("categories"), list):
        raise ValueError("initial_library.json must contain a categories list")
    return data


def image_guess_requires_image() -> bool:
    """True only when the question model itself rejects a missing image."""
    from db.models import GameQuestion

    return GameQuestion.__table__.c.image_url.nullable is not True


def spelling_letters(value: Any) -> list[str]:
    """The app reads letters as a JSON list of strings.

    The file already stores a list. A bare string is wrapped as one entry.
    Nothing is split, joined, or rewritten.
    """
    if isinstance(value, list):
        if any(not isinstance(item, str) for item in value):
            raise ValueError("SPELLING letters must be a list of strings")
        return list(value)
    if isinstance(value, str):
        return [value]
    raise ValueError("SPELLING letters must be a list of strings")


def _require_str(value: Any, label: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{label} must be a string")
    return value


def validate_library(data: dict[str, Any]) -> None:
    """Reject a file that cannot be stored exactly. Does not write."""
    from db.models import GameType

    names = [_require_str(category.get("name"), "category name") for category in data["categories"]]
    if len(names) != len(set(names)):
        raise ValueError("duplicate category name in initial_library.json")
    titles: list[str] = []
    for category in data["categories"]:
        _require_str(category.get("description"), f"description for {category.get('name')}")
        lessons = category.get("lessons")
        if not isinstance(lessons, list):
            raise ValueError(f"{category.get('name')} has no lessons list")
        for lesson in lessons:
            title = _require_str(lesson.get("title"), "lesson title")
            titles.append(title)
            _require_str(lesson.get("overview"), f"overview for {title}")
            steps = lesson.get("steps")
            if not isinstance(steps, list) or not steps:
                raise ValueError(f"{title} has no steps")
            orders = []
            for step in steps:
                if not isinstance(step, dict):
                    raise ValueError(f"{title} has a step that is not an object")
                _require_str(step.get("title"), f"step title in {title}")
                _require_str(step.get("description"), f"step description in {title}")
                if not isinstance(step.get("order"), int):
                    raise ValueError(f"{title} has a step without an integer order")
                orders.append(step["order"])
            if len(orders) != len(set(orders)):
                raise ValueError(f"{title} has two steps with the same order")
            game = lesson.get("game")
            if not isinstance(game, dict):
                raise ValueError(f"{title} has no game")
            game_type = game.get("type")
            if game_type not in GameType.__members__ or game_type == "HYBRID":
                raise ValueError(f"{title} has unknown game type {game_type!r}")
            questions = game.get("questions")
            if not isinstance(questions, list) or not questions:
                raise ValueError(f"{title} has no questions")
            for index, question in enumerate(questions, start=1):
                _require_str(question.get("prompt"), f"{title} question {index} prompt")
                if question.get("hint") is not None:
                    _require_str(question.get("hint"), f"{title} question {index} hint")
                if game_type == "SPELLING":
                    _require_str(question.get("answer"), f"{title} question {index} answer")
                    if len(question["answer"]) > 255:
                        raise ValueError(f"{title} question {index} answer is longer than 255 characters")
                    spelling_letters(question.get("letters"))
                else:
                    options = question.get("options")
                    if not isinstance(options, list) or any(not isinstance(item, str) for item in options):
                        raise ValueError(f"{title} question {index} options must be a list of strings")
                    correct = question.get("correct")
                    if not isinstance(correct, str) or options.count(correct) != 1:
                        raise ValueError(f"{title} question {index} correct must match exactly one option")
                    if any(len(item) > 255 for item in options):
                        raise ValueError(f"{title} question {index} option is longer than 255 characters")
    if len(titles) != len(set(titles)):
        raise ValueError("duplicate lesson title in initial_library.json")


def _lesson_counts(lesson: dict[str, Any]) -> tuple[int, int]:
    return len(lesson["steps"]), len(lesson["game"]["questions"])


def plan(db: Any, data: dict[str, Any]) -> dict[str, Any]:
    """Decide creates and skips from the current rows. Does not write."""
    from db.models import Category

    validate_library(data)
    json_names = {category["name"] for category in data["categories"]}
    existing_categories = {row.name: row for row in db.query(Category).all()}
    from db.models import Skill

    existing_titles = {row.title for row in db.query(Skill.title, Skill.id).all()}

    untouched = []
    for category in sorted(existing_categories.values(), key=lambda row: row.id):
        if category.name in json_names:
            continue
        untouched.append({
            "id": category.id,
            "name": category.name,
            "description": category.description,
            "skills": [
                {"id": skill.id, "title": skill.title, "game_id": skill.game.id if skill.game else None}
                for skill in category.skills
            ],
        })

    creates: list[dict[str, Any]] = []
    skipped_categories: list[dict[str, Any]] = []
    skipped_lessons: list[dict[str, Any]] = []
    needs_image = image_guess_requires_image()

    for category in data["categories"]:
        name = category["name"]
        existing = existing_categories.get(name)
        if existing is None:
            bucket: dict[str, Any] = {
                "action": "create",
                "name": name,
                "description": category["description"],
                "lessons": [],
            }
            creates.append(bucket)
        else:
            bucket = {
                "action": "reuse",
                "id": existing.id,
                "name": name,
                "description": category["description"],
                "lessons": [],
            }
            skipped_categories.append({"id": existing.id, "name": name, "reason": "name already exists"})
            creates.append(bucket)
        for lesson in category["lessons"]:
            title = lesson["title"]
            if lesson["game"]["type"] == "IMAGE_GUESS" and needs_image:
                skipped_lessons.append({
                    "title": title,
                    "reason": "IMAGE_GUESS requires game_questions.image_url and this lesson has no image",
                })
                continue
            if title in existing_titles:
                skipped_lessons.append({"title": title, "reason": "title already exists"})
                continue
            steps, questions = _lesson_counts(lesson)
            bucket["lessons"].append({
                "title": title,
                "game_type": lesson["game"]["type"],
                "steps": steps,
                "questions": questions,
                "lesson": lesson,
            })

    lesson_rows = [lesson for category in creates for lesson in category["lessons"]]
    return {
        "untouched": untouched,
        "categories": creates,
        "skipped_categories": skipped_categories,
        "skipped_lessons": skipped_lessons,
        "created": {
            "categories": sum(1 for category in creates if category["action"] == "create"),
            "lessons": len(lesson_rows),
            "steps": sum(lesson["steps"] for lesson in lesson_rows),
            "games": len(lesson_rows),
            "questions": sum(lesson["questions"] for lesson in lesson_rows),
        },
        "image_guess_requires_image": needs_image,
    }


def apply(db: Any, planned: dict[str, Any]) -> None:
    """Insert the planned rows. Caller commits or rolls back."""
    from db.models import Category, Game, GameOption, GameQuestion, GameType, Skill, Step

    for category_plan in planned["categories"]:
        if category_plan["action"] == "create":
            category = Category(
                name=category_plan["name"],
                description=category_plan["description"],
                thumbnail_url=None,
            )
            db.add(category)
            db.flush()
        else:
            category = db.query(Category).filter(Category.id == category_plan["id"]).one()
            if category.name != category_plan["name"]:
                raise RuntimeError(f"category {category_plan['id']} name changed during seed")

        for item in category_plan["lessons"]:
            lesson = item["lesson"]
            if db.query(Skill.id).filter(Skill.title == lesson["title"]).first():
                raise RuntimeError(f"lesson {lesson['title']!r} appeared during seed")
            skill = Skill(
                category_id=category.id,
                title=lesson["title"],
                overview=lesson["overview"],
                thumbnail_url=None,
                video_url=None,
                categories=[],
                category_ids=[category.id],
            )
            db.add(skill)
            db.flush()

            for step in sorted(lesson["steps"], key=lambda row: row["order"]):
                db.add(Step(
                    skill_id=skill.id,
                    title=step["title"],
                    description=step["description"],
                    thumbnail_url=None,
                ))
            db.flush()

            game = Game(skill_id=skill.id)
            db.add(game)
            db.flush()

            for question in lesson["game"]["questions"]:
                question_type = GameType[question.get("type") or lesson["game"]["type"]]
                if question_type == GameType.SPELLING:
                    row = GameQuestion(
                        game_id=game.id,
                        question_type=question_type,
                        text=question["prompt"],
                        hint=question.get("hint"),
                        image_url=None,
                        answer=question["answer"],
                        letters=spelling_letters(question["letters"]),
                    )
                    db.add(row)
                    db.flush()
                else:
                    row = GameQuestion(
                        game_id=game.id,
                        question_type=question_type,
                        text=question["prompt"],
                        hint=question.get("hint"),
                        image_url=None,
                        answer=None,
                        letters=None,
                    )
                    db.add(row)
                    db.flush()
                    for option in question["options"]:
                        db.add(GameOption(
                            question_id=row.id,
                            text=option,
                            is_correct=option == question["correct"],
                        ))
            db.flush()
            _check_lesson(db, skill.id, lesson)

    db.flush()


def _check_lesson(db: Any, skill_id: int, lesson: dict[str, Any]) -> None:
    """Compare the flushed rows with the file. Raises before commit on any drift."""
    from db.models import Skill

    skill = db.query(Skill).filter(Skill.id == skill_id).one()
    if skill.title != lesson["title"] or skill.overview != lesson["overview"]:
        raise RuntimeError(f"stored text does not match the file for {lesson['title']!r}")
    if skill.category_ids != [skill.category_id]:
        raise RuntimeError(f"category_ids was not stored for {lesson['title']!r}")
    if skill.thumbnail_url or skill.video_url:
        raise RuntimeError(f"thumbnail or video was set for {lesson['title']!r}")

    steps = sorted(lesson["steps"], key=lambda row: row["order"])
    stored_steps = sorted(skill.steps, key=lambda row: row.id)
    if [(row.title, row.description) for row in stored_steps] != [(row["title"], row["description"]) for row in steps]:
        raise RuntimeError(f"steps do not match the file for {lesson['title']!r}")
    if any(row.thumbnail_url for row in stored_steps):
        raise RuntimeError(f"a step thumbnail was set for {lesson['title']!r}")

    if not skill.game:
        raise RuntimeError(f"game was not stored for {lesson['title']!r}")
    stored_questions = sorted(skill.game.questions, key=lambda row: row.id)
    file_questions = lesson["game"]["questions"]
    if len(stored_questions) != len(file_questions):
        raise RuntimeError(f"question count does not match for {lesson['title']!r}")
    for stored, source in zip(stored_questions, file_questions):
        stored_type = getattr(stored.question_type, "name", stored.question_type)
        expected_type = source.get("type") or lesson["game"]["type"]
        if stored_type != expected_type:
            raise RuntimeError(f"question type does not match for {lesson['title']!r}")
        if stored.text != source["prompt"] or stored.hint != source.get("hint") or stored.image_url:
            raise RuntimeError(f"question text does not match for {lesson['title']!r}")
        if expected_type == "SPELLING":
            if stored.answer != source["answer"] or stored.letters != spelling_letters(source["letters"]):
                raise RuntimeError(f"spelling answer does not match for {lesson['title']!r}")
            if stored.options:
                raise RuntimeError(f"spelling question gained options for {lesson['title']!r}")
        else:
            if stored.answer is not None or stored.letters is not None:
                raise RuntimeError(f"choice question stored an answer string for {lesson['title']!r}")
            options = sorted(stored.options, key=lambda option: option.id)
            if [option.text for option in options] != source["options"]:
                raise RuntimeError(f"options do not match for {lesson['title']!r}")
            correct = [option.text for option in options if option.is_correct]
            if correct != [source["correct"]]:
                raise RuntimeError(f"correct option does not match for {lesson['title']!r}")


def table_counts(db: Any) -> dict[str, int]:
    from db.models import Category, Game, GameOption, GameQuestion, Skill, Step

    return {
        "categories": db.query(Category).count(),
        "lessons": db.query(Skill).count(),
        "steps": db.query(Step).count(),
        "games": db.query(Game).count(),
        "questions": db.query(GameQuestion).count(),
        "options": db.query(GameOption).count(),
    }


def print_plan(planned: dict[str, Any], dry_run: bool) -> None:
    verb = "would create" if dry_run else "creating"
    print(f"image_guess_requires_image={planned['image_guess_requires_image']}")
    print("publish flag: none. A skill row is listed like one created by POST /api/learning/skills.")
    print("not stored (no column): area, minutes_draft_only, ages_draft_only")
    print("thumbnails: left empty")
    if not planned["untouched"]:
        print("untouched existing categories: none")
    for category in planned["untouched"]:
        skills = ", ".join(
            f"id={skill['id']} title={skill['title']!r} game_id={skill['game_id']}" for skill in category["skills"]
        ) or "(no skills)"
        print(f"left alone: category id={category['id']} name={category['name']!r} skills: {skills}")
    for category in planned["skipped_categories"]:
        print(f"skip category {category['name']!r}: {category['reason']}")
    for lesson in planned["skipped_lessons"]:
        print(f"skip lesson {lesson['title']!r}: {lesson['reason']}")
    for category in planned["categories"]:
        if category["action"] == "create":
            print(f"{verb} category {category['name']!r} ({len(category['lessons'])} lessons)")
        elif category["lessons"]:
            print(f"{verb} {len(category['lessons'])} lessons in existing category {category['name']!r}")
        for lesson in category["lessons"]:
            print(
                f"  {verb} lesson {lesson['title']!r} "
                f"game={lesson['game_type']} steps={lesson['steps']} questions={lesson['questions']}"
            )
    created = planned["created"]
    label = "would create" if dry_run else "created"
    print(
        f"{label}: categories={created['categories']} lessons={created['lessons']} "
        f"steps={created['steps']} games={created['games']} questions={created['questions']}"
    )


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Seed the local lesson library.")
    parser.add_argument("--dry-run", action="store_true", help="Print the plan and write nothing.")
    args = parser.parse_args()

    assert_local_database()
    from db.models import SessionLocal

    data = load_library()
    db = SessionLocal()
    try:
        before = table_counts(db)
        planned = plan(db, data)
        print(f"rows before: {before}")
        print_plan(planned, args.dry_run)
        if args.dry_run:
            db.rollback()
            print("dry-run: wrote nothing")
            return 0
        apply(db, planned)
        db.commit()
        after = table_counts(db)
        print(f"rows after: {after}")
        print("committed")
        return 0
    except Exception as exc:
        db.rollback()
        print(f"Rolled back. Nothing was saved. {public_error(exc)}", file=sys.stderr)
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
