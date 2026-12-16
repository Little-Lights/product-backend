"""Phase 5: lesson categories, counts, library, bulk add, progress, play, hints.

Categories, lessons and games are made inside each test's own throwaway
database, the way an admin would make them; nothing is seeded in the app.
"""
from collections.abc import Iterator
from typing import Any, Callable

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from tests.test_family import add_child, join, profile_id, sign_in

PARENT = "parent.a@example.com"
HELPER = "helper.b@example.com"
STRANGER = "stranger.x@example.com"
ADMIN = "admin.z@example.com"


@pytest.fixture
def db_factory() -> Iterator[Any]:
    from db.models import Base

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    yield sessionmaker(bind=engine, autoflush=False)
    engine.dispose()


@pytest.fixture
def make(app: Any, db_factory: Any) -> Iterator[Callable[[], TestClient]]:
    from db.models import get_db

    def override() -> Iterator[Any]:
        db = db_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override
    try:
        yield lambda: TestClient(app)
    finally:
        app.dependency_overrides.clear()


@pytest.fixture
def codes(monkeypatch: pytest.MonkeyPatch) -> list:
    import routers.email_auth as email_auth

    sent: list = []

    def fake(to_email: str, code: str) -> bool:
        sent.append((to_email, code))
        return True

    monkeypatch.setattr(email_auth, "send_sign_in_code_email", fake)
    return sent


def catalog(db_factory: Any) -> dict:
    """Two categories, three lessons, one quiz game with a hint and one spelling game."""
    from db.models import Category, Game, GameOption, GameQuestion, GameType, Skill

    db = db_factory()
    feet = Category(name="Getting dressed", description="Clothes")
    talk = Category(name="Talking", description="Words")
    db.add_all([feet, talk])
    db.flush()
    socks = Skill(category_id=feet.id, title="Socks on", overview="Put socks on", category_ids=[talk.id])
    shoes = Skill(category_id=feet.id, title="Shoes on", overview="Put shoes on")
    words = Skill(category_id=talk.id, title="Say sock", overview="Spell sock")
    db.add_all([socks, shoes, words])
    db.flush()
    quiz = Game(skill_id=socks.id, game_type=GameType.QUIZ)
    spell = Game(skill_id=words.id, game_type=GameType.SPELLING)
    db.add_all([quiz, spell])
    db.flush()
    q1 = GameQuestion(game_id=quiz.id, text="Which one goes on your feet?", hint="Think toes")
    q2 = GameQuestion(game_id=quiz.id, text="Which one is soft?")
    q3 = GameQuestion(game_id=spell.id, text="Spell sock", answer="sock", letters=["s", "o", "c", "k"])
    db.add_all([q1, q2, q3])
    db.flush()
    hat = GameOption(question_id=q1.id, text="hat", is_correct=False)
    sock = GameOption(question_id=q1.id, text="sock", is_correct=True)
    rock = GameOption(question_id=q2.id, text="rock", is_correct=False)
    wool = GameOption(question_id=q2.id, text="wool", is_correct=True)
    db.add_all([hat, sock, rock, wool])
    db.commit()
    ids = {
        "feet": feet.id, "talk": talk.id, "socks": socks.id, "shoes": shoes.id, "words": words.id,
        "q1": q1.id, "q2": q2.id, "q3": q3.id, "hat": hat.id, "sock": sock.id, "rock": rock.id, "wool": wool.id,
    }
    db.close()
    return ids


def admin(make: Any, codes: list, db_factory: Any) -> TestClient:
    from db.models import User

    client = sign_in(make, codes, ADMIN)
    db = db_factory()
    db.query(User).filter(User.email == ADMIN).update({"is_admin": True})
    db.commit()
    db.close()
    return client


def setup(make: Any, codes: list, db_factory: Any) -> tuple:
    ids = catalog(db_factory)
    parent = sign_in(make, codes, PARENT)
    child_id = add_child(db_factory, profile_id(parent))
    return parent, child_id, ids


# ---------- categories ----------

def test_skill_categories_admin_only_and_validated(make: Any, codes: list, db_factory: Any) -> None:
    parent, _, ids = setup(make, codes, db_factory)
    url = f"/api/learning/skills/{ids['shoes']}/categories"
    assert parent.put(url, json={"category_ids": [ids["feet"], ids["talk"]]}).status_code in (401, 403)
    boss = admin(make, codes, db_factory)
    response = boss.put(url, json={"category_ids": [ids["talk"], ids["feet"], ids["talk"]]})
    assert response.status_code == 200 and response.json()["category_ids"] == [ids["feet"], ids["talk"]]
    assert response.json()["category_id"] == ids["feet"]
    missing = boss.put(url, json={"category_ids": [ids["feet"], 999]})
    assert missing.status_code == 400 and missing.json() == {
        "detail": "Some categories don't exist.", "code": "unknown_category", "missing": [999]
    }
    no_main = boss.put(url, json={"category_ids": [ids["talk"]]})
    assert no_main.status_code == 400 and no_main.json()["code"] == "main_category_missing"
    assert boss.put("/api/learning/skills/999/categories", json={"category_ids": []}).status_code == 404
    # Main's skill routes still work and now also show category_ids.
    skill = parent.get(f"/api/learning/skills/{ids['shoes']}").json()
    assert skill["category_id"] == ids["feet"] and skill["category_ids"] == [ids["feet"], ids["talk"]]
    old = parent.get("/api/learning/categories").json()["categories"]
    assert {c["name"]: c["skill_count"] for c in old} == {"Getting dressed": 2, "Talking": 1}


def test_category_summary_counts(make: Any, codes: list, db_factory: Any) -> None:
    parent, child_id, ids = setup(make, codes, db_factory)
    plain = parent.get("/api/learning/categories/summary").json()["categories"]
    assert {c["name"]: c["lesson_count"] for c in plain} == {"Getting dressed": 2, "Talking": 2}
    assert "added_count" not in plain[0]
    parent.post("/api/learning/schedule/bulk", json={
        "child_id": child_id, "skill_ids": [ids["socks"]], "days": ["Mon"], "time_of_day": "MORNING"})
    parent.post("/api/game/submit", json={"child_id": child_id, "answers": [
        {"question_id": ids["q1"], "option_id": ids["sock"]}, {"question_id": ids["q2"], "option_id": ids["wool"]}]})
    mine = parent.get("/api/learning/categories/summary", params={"child_id": child_id}).json()["categories"]
    talk = next(c for c in mine if c["name"] == "Talking")
    assert talk["lesson_count"] == 2 and talk["added_count"] == 1 and talk["done_count"] == 1
    stranger = sign_in(make, codes, STRANGER)
    assert stranger.get("/api/learning/categories/summary", params={"child_id": child_id}).status_code == 404


def test_library_search_filter_and_marks(make: Any, codes: list, db_factory: Any) -> None:
    parent, child_id, ids = setup(make, codes, db_factory)
    assert [s["title"] for s in parent.get("/api/learning/library").json()["skills"]] == ["Say sock", "Shoes on", "Socks on"]
    found = parent.get("/api/learning/library", params={"q": "sock"}).json()["skills"]
    assert [s["title"] for s in found] == ["Say sock", "Socks on"]
    talk = parent.get("/api/learning/library", params={"category_id": ids["talk"]}).json()["skills"]
    assert {s["title"] for s in talk} == {"Say sock", "Socks on"}
    parent.post("/api/learning/schedule", json={
        "child_id": child_id, "skill_id": ids["shoes"], "days": ["Tue"], "time_of_day": "BEDTIME"})
    marked = parent.get("/api/learning/library", params={"child_id": child_id}).json()["skills"]
    by_title = {s["title"]: s for s in marked}
    assert by_title["Shoes on"]["added"] is True and by_title["Socks on"]["added"] is False
    assert by_title["Socks on"]["question_count"] == 2 and by_title["Socks on"]["done"] is False
    stranger = sign_in(make, codes, STRANGER)
    assert stranger.get("/api/learning/library", params={"child_id": child_id}).status_code == 404


# ---------- bulk add ----------

def test_bulk_add_reports_added_and_skipped(make: Any, codes: list, db_factory: Any) -> None:
    parent, child_id, ids = setup(make, codes, db_factory)
    parent.post("/api/learning/schedule", json={
        "child_id": child_id, "skill_id": ids["shoes"], "days": ["Mon"], "time_of_day": "MORNING"})
    response = parent.post("/api/learning/schedule/bulk", json={
        "child_id": child_id, "skill_ids": [ids["socks"], ids["shoes"], ids["words"], ids["socks"]],
        "days": ["Mon", "Wed"], "time_of_day": "AFTER_DINNER"})
    assert response.status_code == 201, response.text
    body = response.json()
    assert [item["skill_id"] for item in body["added"]] == [ids["socks"], ids["words"]]
    assert body["added"][0]["days"] == ["Mon", "Wed"] and body["added"][0]["time_of_day"] == "AFTER_DINNER"
    assert body["skipped"] == [
        {"skill_id": ids["shoes"], "reason": "already_added"},
        {"skill_id": ids["socks"], "reason": "repeated_in_request"},
    ]
    assert len(parent.get(f"/api/learning/children/{child_id}/schedule").json()["schedule"]) == 3


def test_bulk_add_is_all_or_nothing(make: Any, codes: list, db_factory: Any) -> None:
    parent, child_id, ids = setup(make, codes, db_factory)
    response = parent.post("/api/learning/schedule/bulk", json={
        "child_id": child_id, "skill_ids": [ids["socks"], 999], "days": ["Mon"], "time_of_day": "MORNING"})
    assert response.status_code == 404 and response.json()["missing"] == [999]
    assert parent.get(f"/api/learning/children/{child_id}/schedule").json()["schedule"] == []
    bad = parent.post("/api/learning/schedule/bulk", json={
        "child_id": child_id, "skill_ids": [], "days": ["Mon"], "time_of_day": "MORNING"})
    assert bad.status_code == 422
    bad_day = parent.post("/api/learning/schedule/bulk", json={
        "child_id": child_id, "skill_ids": [ids["socks"]], "days": ["Funday"], "time_of_day": "MORNING"})
    assert bad_day.status_code == 422


def test_bulk_add_permissions(make: Any, codes: list, db_factory: Any) -> None:
    parent, child_id, ids = setup(make, codes, db_factory)
    body = {"child_id": child_id, "skill_ids": [ids["socks"]], "days": ["Mon"], "time_of_day": "MORNING"}
    guardian, _ = join(make, codes, db_factory, parent, HELPER, role="GUARDIAN")
    assert guardian.post("/api/learning/schedule/bulk", json=body).status_code == 403
    stranger = sign_in(make, codes, STRANGER)
    assert stranger.post("/api/learning/schedule/bulk", json=body).status_code == 404
    assert parent.post("/api/learning/schedule/bulk", json={**body, "child_id": 999}).status_code == 404
    boss = admin(make, codes, db_factory)
    assert boss.post("/api/learning/schedule/bulk", json=body).status_code == 404  # same rule as main's POST /schedule


# ---------- play, check, hints, progress ----------

def test_play_check_and_hint_are_scored_on_submit(make: Any, codes: list, db_factory: Any) -> None:
    parent, child_id, ids = setup(make, codes, db_factory)
    play = parent.get(f"/api/game/skill/{ids['socks']}/play", params={"child_id": child_id}).json()
    assert play["done"] is False and play["hinted_question_ids"] == []
    assert [q["id"] for q in play["game"]["questions"]] == [ids["q1"], ids["q2"]]
    assert "is_correct" not in play["game"]["questions"][0]["options"][0]
    check = parent.post(f"/api/game/questions/{ids['q1']}/check", json={"child_id": child_id, "option_id": ids["hat"]})
    assert check.json() == {"question_id": ids["q1"], "correct": False}
    hint = parent.post(f"/api/game/questions/{ids['q1']}/hint/use", json={"child_id": child_id}).json()
    assert hint["hint"] == "Think toes" and hint["show_option_id"] == ids["sock"] and hint["recorded"] is True
    again = parent.post(f"/api/game/questions/{ids['q1']}/hint/use", json={"child_id": child_id}).json()
    assert again["recorded"] is False
    assert parent.get(f"/api/game/skill/{ids['socks']}/play", params={"child_id": child_id}).json()["hinted_question_ids"] == [ids["q1"]]
    # The app forgot used_hint; the recorded "Show me" still counts.
    result = parent.post("/api/game/submit", json={"child_id": child_id, "answers": [
        {"question_id": ids["q1"], "option_id": ids["sock"]}, {"question_id": ids["q2"], "option_id": ids["rock"]}]}).json()
    assert result["hints_used"] == 1 and result["hint_cost"] == 5 and result["correct_answers"] == 1
    assert result["points_earned"] == 10 - 5 + 0 + 25
    attempts = parent.get(f"/api/game/attempts/{child_id}").json()["attempts"]
    assert attempts[0]["hints_used"] == 1 and attempts[0]["hint_question_ids"] == [ids["q1"]]
    assert attempts[0]["correct_answers"] == 1 and attempts[0]["total_questions"] == 2
    play = parent.get(f"/api/game/skill/{ids['socks']}/play", params={"child_id": child_id}).json()
    assert play["done"] is True and play["score"] == 30 and play["hinted_question_ids"] == []


def test_check_and_hint_errors(make: Any, codes: list, db_factory: Any) -> None:
    parent, child_id, ids = setup(make, codes, db_factory)
    check = lambda qid, **b: parent.post(f"/api/game/questions/{qid}/check", json={"child_id": child_id, **b})  # noqa: E731
    assert check(ids["q1"]).json()["code"] == "option_required"
    assert check(ids["q1"], option_id=ids["wool"]).json()["code"] == "wrong_option"
    assert check(ids["q3"]).json()["code"] == "text_required"
    assert check(ids["q3"], text=" SOCK ").json()["correct"] is True
    assert check(999, text="x").status_code == 404
    assert parent.post(f"/api/game/questions/{ids['q2']}/hint/use", json={"child_id": child_id}).json()["code"] == "hint_not_found"
    assert parent.get("/api/game/skill/999/play", params={"child_id": child_id}).json()["code"] == "game_not_found"
    assert parent.get(f"/api/game/skill/{ids['socks']}/play", params={"child_id": 999}).status_code == 404


def test_play_routes_refuse_other_families(make: Any, codes: list, db_factory: Any) -> None:
    _, child_id, ids = setup(make, codes, db_factory)
    stranger = sign_in(make, codes, STRANGER)
    assert stranger.get(f"/api/game/skill/{ids['socks']}/play", params={"child_id": child_id}).status_code == 404
    assert stranger.post(f"/api/game/questions/{ids['q1']}/hint/use", json={"child_id": child_id}).status_code == 404
    assert stranger.post(f"/api/game/questions/{ids['q1']}/check", json={"child_id": child_id, "option_id": ids["sock"]}).status_code == 404
    assert stranger.get(f"/api/learning/children/{child_id}/progress").status_code == 404


def test_progress(make: Any, codes: list, db_factory: Any) -> None:
    parent, child_id, ids = setup(make, codes, db_factory)
    assert parent.get(f"/api/learning/children/{child_id}/progress").json()["lessons_total"] == 0
    parent.post("/api/learning/schedule/bulk", json={
        "child_id": child_id, "skill_ids": [ids["socks"], ids["shoes"]], "days": ["Mon"], "time_of_day": "MORNING"})
    parent.post(f"/api/game/questions/{ids['q1']}/hint/use", json={"child_id": child_id})
    parent.post("/api/game/submit", json={"child_id": child_id, "answers": [
        {"question_id": ids["q1"], "option_id": ids["sock"]}, {"question_id": ids["q2"], "option_id": ids["wool"]}]})
    body = parent.get(f"/api/learning/children/{child_id}/progress").json()
    assert body["lessons_total"] == 2 and body["lessons_done"] == 1 and body["hints_used"] == 1
    socks = next(item for item in body["lessons"] if item["skill_id"] == ids["socks"])
    assert socks["plays"] == 1 and socks["last_score"] == 40 and socks["correct_answers"] == 2
    assert "streak" not in str(body)


# ---------- child mode ----------

def test_child_mode_allows_child_play_routes_only(make: Any, codes: list, db_factory: Any) -> None:
    parent, child_id, ids = setup(make, codes, db_factory)
    sibling = add_child(db_factory, profile_id(parent), name="Leo")
    parent.post("/api/auth/child-pin", json={"pin": "2468"})
    assert parent.post("/api/auth/child-mode", json={"child_id": child_id}).status_code == 200
    allowed = [
        parent.get(f"/api/game/skill/{ids['socks']}/play", params={"child_id": child_id}),
        parent.post(f"/api/game/questions/{ids['q1']}/check", json={"child_id": child_id, "option_id": ids["sock"]}),
        parent.post(f"/api/game/questions/{ids['q1']}/hint/use", json={"child_id": child_id}),
        parent.get("/api/learning/library"),
        parent.get("/api/learning/library", params={"child_id": child_id}),
        parent.get("/api/learning/categories/summary", params={"child_id": child_id}),
    ]
    for response in allowed:
        assert response.status_code == 200, response.text
    refused = [
        parent.get(f"/api/game/skill/{ids['socks']}/play", params={"child_id": sibling}),
        parent.post(f"/api/game/questions/{ids['q1']}/check", json={"child_id": sibling, "option_id": ids["sock"]}),
        parent.post(f"/api/game/questions/{ids['q1']}/hint/use", json={"child_id": sibling}),
        parent.get("/api/learning/library", params={"child_id": sibling}),
        parent.get("/api/learning/categories/summary", params={"child_id": sibling}),
        parent.post("/api/learning/schedule/bulk", json={
            "child_id": child_id, "skill_ids": [ids["shoes"]], "days": ["Mon"], "time_of_day": "MORNING"}),
        parent.get(f"/api/learning/children/{child_id}/progress"),
        parent.put(f"/api/learning/skills/{ids['shoes']}/categories", json={"category_ids": [ids["feet"]]}),
    ]
    for response in refused:
        assert response.status_code == 403 and response.json()["code"] == "child_mode"
    assert parent.post("/api/auth/child-mode/exit", json={"pin": "2468"}).status_code == 200
    assert parent.get(f"/api/learning/children/{child_id}/progress").status_code == 200
