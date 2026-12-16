"""Win and loss plays, jar coins, Pip's mini-games, and the child-mode guard.

Games are made inside each test's throwaway database. Nothing here touches
the littlelights database or a remote server.
"""
from collections.abc import Iterator
from typing import Any, Callable

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from tests.test_family import add_child, profile_id, sign_in
from tests.test_learning_extra import catalog

PARENT = "parent.a@example.com"
STRANGER = "stranger.x@example.com"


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


def setup(make: Any, codes: list, db_factory: Any) -> tuple:
    ids = catalog(db_factory)
    parent = sign_in(make, codes, PARENT)
    child_id = add_child(db_factory, profile_id(parent))
    return parent, child_id, ids


def quiz_body(child_id: int, ids: dict, right: bool) -> dict:
    return {
        "child_id": child_id,
        "skill_id": ids["socks"],
        "answers": [
            {"question_id": ids["q1"], "option_id": ids["sock"] if right else ids["hat"]},
            {"question_id": ids["q2"], "option_id": ids["wool"] if right else ids["rock"]},
        ],
    }


def points_of(db_factory: Any, child_id: int) -> int:
    from db.models import Child

    db = db_factory()
    points = db.query(Child).filter(Child.id == child_id).one().points
    db.close()
    return points


def jar_of(db_factory: Any, child_id: int) -> int:
    from db.models import CoinPrefs

    db = db_factory()
    row = db.query(CoinPrefs).filter(CoinPrefs.child_id == child_id).first()
    coins = int(row.coins) if row is not None else 0
    db.close()
    return coins


def attempt_count(db_factory: Any, child_id: int) -> int:
    from db.models import GameAttempt

    db = db_factory()
    count = db.query(GameAttempt).filter(GameAttempt.child_id == child_id).count()
    db.close()
    return count


def test_win_pays_five_coins_once_per_day(make: Any, codes: list, db_factory: Any) -> None:
    from db.models import CoinLedger

    parent, child_id, ids = setup(make, codes, db_factory)
    before = points_of(db_factory, child_id)
    first = parent.post("/api/game/play/submit", json=quiz_body(child_id, ids, True))
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["won"] is True and body["correct_answers"] == 2 and body["total_questions"] == 2
    assert body["coins_earned"] == 5 and body["jar"]["coins"] == 5
    assert body["points_earned"] == 20 + 25 and body["child_points"] == before + 45
    assert body["results"] == [
        {"question_id": ids["q1"], "correct": True},
        {"question_id": ids["q2"], "correct": True},
    ]
    assert len(body["jar"]) == 2 and "goal_reward_id" in body["jar"]

    again = parent.post("/api/game/play/submit", json=quiz_body(child_id, ids, True))
    assert again.status_code == 200, again.text
    second = again.json()
    assert second["won"] is True and second["coins_earned"] == 0 and second["jar"]["coins"] == 5
    assert second["points_earned"] == 0 and second["child_points"] == body["child_points"]
    assert second["attempt_id"] != body["attempt_id"]
    assert attempt_count(db_factory, child_id) == 2
    assert jar_of(db_factory, child_id) == 5

    db = db_factory()
    ledger = db.query(CoinLedger).filter(CoinLedger.child_id == child_id).all()
    db.close()
    assert len(ledger) == 1 and ledger[0].kind == "EARN_GAME" and ledger[0].delta == 5
    assert ledger[0].ref_id.startswith(f"g{body['game_id']}c{child_id}d") and len(ledger[0].ref_id) <= 36


def test_loss_saves_an_attempt_and_pays_nothing(make: Any, codes: list, db_factory: Any) -> None:
    from db.models import CoinLedger

    parent, child_id, ids = setup(make, codes, db_factory)
    before = points_of(db_factory, child_id)
    response = parent.post("/api/game/play/submit", json=quiz_body(child_id, ids, False))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["won"] is False and body["correct_answers"] == 0
    assert body["coins_earned"] == 0 and body["jar"]["coins"] == 0
    # Leaderboard still uses main's first-play formula (completion bonus). The jar is untouched.
    assert body["points_earned"] == 25 and body["child_points"] == before + 25
    assert attempt_count(db_factory, child_id) == 1
    assert jar_of(db_factory, child_id) == 0
    db = db_factory()
    assert db.query(CoinLedger).filter(CoinLedger.child_id == child_id).count() == 0
    db.close()


def test_replay_after_a_win_adds_no_leaderboard_points(make: Any, codes: list, db_factory: Any) -> None:
    parent, child_id, ids = setup(make, codes, db_factory)
    parent.post("/api/game/play/submit", json=quiz_body(child_id, ids, True))
    locked = points_of(db_factory, child_id)
    loss = parent.post("/api/game/play/submit", json=quiz_body(child_id, ids, False))
    assert loss.status_code == 200
    assert loss.json()["won"] is False and loss.json()["points_earned"] == 0
    assert loss.json()["coins_earned"] == 0 and loss.json()["jar"]["coins"] == 5
    assert points_of(db_factory, child_id) == locked
    assert attempt_count(db_factory, child_id) == 2


def test_image_guess_without_an_uploaded_image_is_accepted(make: Any, codes: list, db_factory: Any) -> None:
    from db.models import Game, GameOption, GameQuestion, GameType, Skill

    parent, child_id, ids = setup(make, codes, db_factory)
    db = db_factory()
    skill = Skill(category_id=ids["feet"], title="Clothes for the weather", overview="What to wear")
    db.add(skill)
    db.flush()
    game = Game(skill_id=skill.id, game_type=GameType.IMAGE_GUESS)
    db.add(game)
    db.flush()
    question = GameQuestion(game_id=game.id, text="What keeps you dry?", image_url=None)
    db.add(question)
    db.flush()
    wrong = GameOption(question_id=question.id, text="sandals", is_correct=False)
    right = GameOption(question_id=question.id, text="coat", is_correct=True)
    db.add_all([wrong, right])
    db.commit()
    skill_id, question_id, right_id, wrong_id = skill.id, question.id, right.id, wrong.id
    db.close()

    payload = {
        "child_id": child_id,
        "skill_id": skill_id,
        "answers": [{"question_id": question_id, "option_id": right_id}],
    }
    old = parent.post("/api/game/submit", json={"child_id": child_id, "answers": payload["answers"]})
    assert old.status_code == 400
    played = parent.post("/api/game/play/submit", json=payload)
    assert played.status_code == 200, played.text
    assert played.json()["won"] is True and played.json()["coins_earned"] == 5
    missed = parent.post("/api/game/play/submit", json={
        "child_id": child_id,
        "skill_id": skill_id,
        "answers": [{"question_id": question_id, "option_id": wrong_id}],
    })
    assert missed.status_code == 200 and missed.json()["won"] is False and missed.json()["points_earned"] == 0


def test_mini_win_and_loss(make: Any, codes: list, db_factory: Any) -> None:
    from db.models import MiniGamePlay

    parent, child_id, _ids = setup(make, codes, db_factory)
    bad = parent.post("/api/game/mini/submit", json={"child_id": child_id, "game_key": "nope", "won": True})
    assert bad.status_code == 400

    win = parent.post("/api/game/mini/submit", json={"child_id": child_id, "game_key": "rain", "won": True})
    assert win.status_code == 200, win.text
    assert win.json()["won"] is True and win.json()["coins_earned"] == 5 and win.json()["jar"]["coins"] == 5
    again = parent.post("/api/game/mini/submit", json={"child_id": child_id, "game_key": "rain", "won": True})
    assert again.json()["coins_earned"] == 0 and again.json()["jar"]["coins"] == 5

    loss = parent.post("/api/game/mini/submit", json={"child_id": child_id, "game_key": "snack", "won": False})
    assert loss.status_code == 200
    assert loss.json()["won"] is False and loss.json()["coins_earned"] == 0 and loss.json()["jar"]["coins"] == 5

    order = parent.post("/api/game/mini/submit", json={"child_id": child_id, "game_key": "order", "won": True})
    assert order.json()["coins_earned"] == 5 and order.json()["jar"]["coins"] == 10

    db = db_factory()
    rows = db.query(MiniGamePlay).filter(MiniGamePlay.child_id == child_id).all()
    db.close()
    assert sorted((row.game_key, bool(row.won)) for row in rows) == [("order", True), ("rain", True), ("rain", True), ("snack", False)]

    listed = parent.get(f"/api/game/children/{child_id}/results").json()["results"]
    assert any(row["kind"] == "mini" and row["game_key"] == "snack" and row["won"] is False for row in listed)
    assert any(row["kind"] == "mini" and row["game_key"] == "rain" and row["won"] is True for row in listed)


def test_hint_spends_one_coin(make: Any, codes: list, db_factory: Any) -> None:
    parent, child_id, _ids = setup(make, codes, db_factory)
    broke = parent.post("/api/game/mini/hint", json={"child_id": child_id, "game_key": "quiz", "ref_id": "hint-1"})
    assert broke.status_code == 409 and broke.json()["code"] == "not_enough_coins"

    won = parent.post("/api/game/mini/submit", json={"child_id": child_id, "game_key": "quiz", "won": True})
    assert won.status_code == 200 and won.json()["coins_earned"] == 5 and won.json()["jar"]["coins"] == 5

    paid = parent.post("/api/game/mini/hint", json={"child_id": child_id, "game_key": "quiz", "ref_id": "hint-1"})
    assert paid.status_code == 200, paid.text
    assert paid.json()["spent"] == 1 and paid.json()["jar"]["coins"] == 4
    again = parent.post("/api/game/mini/hint", json={"child_id": child_id, "game_key": "quiz", "ref_id": "hint-1"})
    assert again.status_code == 200 and again.json()["spent"] == 0 and again.json()["jar"]["coins"] == 4


def test_right_answer_adds_one_coin(make: Any, codes: list, db_factory: Any) -> None:
    parent, child_id, _ids = setup(make, codes, db_factory)
    got = parent.post("/api/game/mini/point", json={"child_id": child_id, "game_key": "quiz", "ref_id": "point-1"})
    assert got.status_code == 200, got.text
    assert got.json()["coins_earned"] == 1 and got.json()["jar"]["coins"] == 1
    again = parent.post("/api/game/mini/point", json={"child_id": child_id, "game_key": "quiz", "ref_id": "point-1"})
    assert again.status_code == 200 and again.json()["coins_earned"] == 0 and again.json()["jar"]["coins"] == 1
    nxt = parent.post("/api/game/mini/point", json={"child_id": child_id, "game_key": "spell", "ref_id": "point-2"})
    assert nxt.status_code == 200 and nxt.json()["coins_earned"] == 1 and nxt.json()["jar"]["coins"] == 2


def test_child_mode_guard_allows_only_the_active_child(make: Any, codes: list, db_factory: Any) -> None:
    parent, child_id, ids = setup(make, codes, db_factory)
    sibling = add_child(db_factory, profile_id(parent), name="Leo")
    assert parent.post("/api/auth/child-pin", json={"pin": "2468"}).status_code == 201
    assert parent.post("/api/auth/child-mode", json={"child_id": child_id}).status_code == 200

    own = parent.post("/api/game/play/submit", json=quiz_body(child_id, ids, True))
    assert own.status_code == 200, own.text
    other = parent.post("/api/game/play/submit", json=quiz_body(sibling, ids, True))
    assert other.status_code == 403 and other.json()["code"] == "child_mode"

    own_mini = parent.post("/api/game/mini/submit", json={"child_id": child_id, "game_key": "order", "won": False})
    assert own_mini.status_code == 200, own_mini.text
    other_mini = parent.post("/api/game/mini/submit", json={"child_id": sibling, "game_key": "order", "won": True})
    assert other_mini.status_code == 403 and other_mini.json()["code"] == "child_mode"

    assert parent.get(f"/api/game/children/{child_id}/results").status_code == 200
    refused = parent.get(f"/api/game/children/{sibling}/results")
    assert refused.status_code == 403 and refused.json()["code"] == "child_mode"

    stranger = sign_in(make, codes, STRANGER)
    assert stranger.post("/api/game/play/submit", json=quiz_body(child_id, ids, True)).status_code == 404
    assert stranger.post("/api/game/mini/submit", json={"child_id": child_id, "game_key": "rain", "won": True}).status_code == 404
