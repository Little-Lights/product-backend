import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

os.environ["STUDIO_GAMES_FORCE_LOCAL"] = "1"

from db.models import LearnGamePack, LearnGameStop, SessionLocal, User
from main import app
from scripts.seed_learn_games import seed
from tests.test_learn_games import PASSWORD, _child, _login, _user


@pytest.fixture(scope="module")
def client():
    db = SessionLocal()
    try:
        seed(db)
    finally:
        db.close()
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def _admin(db, email: str) -> User:
    user = _user(db, email)
    user.is_admin = True
    db.commit()
    db.refresh(user)
    return user


def _cleanup(db):
    db.query(LearnGameStop).filter(LearnGameStop.game_slug == "count-with-pip", LearnGameStop.stop_index > 11).delete()
    db.query(LearnGamePack).delete()
    db.commit()


def test_count_chat_publishes_catalog_stop(client, db):
    _cleanup(db)
    email = f"admin-games-{uuid4().hex[:8]}@example.com"
    admin = _admin(db, email)
    child = _child(db, admin)
    _login(client, email)

    desk = client.get("/studio/games")
    assert desk.status_code == 200
    body = desk.json()
    assert body["is_admin"] is True
    assert any(game["slug"] == "count-with-pip" for game in body["games"])

    chat = client.post("/studio/games/chats", json={"game_slug": "count-with-pip"})
    assert chat.status_code == 200, chat.text
    chat_id = chat.json()["id"]

    drafted = client.post(f"/studio/games/chats/{chat_id}/message", json={"text": "Add a stop that counts apples up to 8"})
    assert drafted.status_code == 200, drafted.text
    draft_body = drafted.json()
    assert draft_body["status"] == "ready"
    assert draft_body["draft"]["kind"] == "stop"
    assert draft_body["draft"]["rules"]["op"] == "count"
    assert draft_body["draft"]["rules"]["max"] == 8
    assert draft_body["preview"]

    published = client.post(f"/studio/games/chats/{chat_id}/publish", json={"scope": "catalog"})
    assert published.status_code == 200, published.text
    assert published.json()["published"]["index"] == 12

    detail = client.get(f"/api/games/count-with-pip?child_id={child.id}")
    assert detail.status_code == 200
    stops = detail.json()["stops"]
    assert len(stops) == 12
    assert stops[-1]["rules"]["op"] == "count"
    assert stops[-1]["rules"]["max"] == 8

    path = client.get(f"/api/children/{child.id}/games/count-with-pip/path")
    assert path.status_code == 200
    assert path.json()["total_stops"] == 12
    _cleanup(db)


def test_parent_cannot_publish_catalog_but_can_publish_personal(client, db):
    _cleanup(db)
    email = f"parent-games-{uuid4().hex[:8]}@example.com"
    user = _user(db, email)
    child = _child(db, user)
    _login(client, email)

    chat = client.post("/studio/games/chats", json={"game_slug": "count-with-pip"})
    chat_id = chat.json()["id"]
    drafted = client.post(f"/studio/games/chats/{chat_id}/message", json={"text": "Add adding up to 6"})
    assert drafted.json()["status"] == "ready"
    assert drafted.json()["draft"]["rules"]["op"] == "add"

    denied = client.post(f"/studio/games/chats/{chat_id}/publish", json={"scope": "catalog"})
    assert denied.status_code == 400

    published = client.post(f"/studio/games/chats/{chat_id}/publish", json={"scope": "personal"})
    assert published.status_code == 200, published.text

    detail = client.get(f"/api/games/count-with-pip?child_id={child.id}")
    stops = detail.json()["stops"]
    assert len(stops) == 12
    assert stops[-1]["rules"]["op"] == "add"
    catalog_stops = db.query(LearnGameStop).filter(LearnGameStop.game_slug == "count-with-pip").count()
    assert catalog_stops == 11
    _cleanup(db)


def test_spelling_pack_and_bad_rhyme_are_checked(client, db):
    _cleanup(db)
    email = f"admin-words-{uuid4().hex[:8]}@example.com"
    admin = _admin(db, email)
    child = _child(db, admin)
    _login(client, email)

    chat = client.post("/studio/games/chats", json={"game_slug": "spelling"})
    chat_id = chat.json()["id"]
    drafted = client.post(f"/studio/games/chats/{chat_id}/message", json={"text": "Please add cake and sun"})
    assert drafted.status_code == 200, drafted.text
    assert drafted.json()["status"] == "ready"
    assert "cake" in drafted.json()["draft"]["words"]

    published = client.post(f"/studio/games/chats/{chat_id}/publish", json={"scope": "catalog"})
    assert published.status_code == 200, published.text
    detail = client.get(f"/api/games/spelling?child_id={child.id}")
    packs = detail.json()["packs"]
    assert packs
    assert "cake" in packs[0]["payload"]["words"]

    rhyme = client.post("/studio/games/chats", json={"game_slug": "rhyme-time"})
    rhyme_id = rhyme.json()["id"]
    bad = client.post(f"/studio/games/chats/{rhyme_id}/message", json={"text": "Add rhyme family at with cat and hat"})
    assert bad.json()["status"] != "ready"
    _cleanup(db)


def test_unknown_game_chat_is_rejected(client, db):
    email = f"parent-bad-{uuid4().hex[:8]}@example.com"
    _user(db, email)
    _login(client, email)
    response = client.post("/studio/games/chats", json={"game_slug": "pips-maze"})
    assert response.status_code == 400
    _ = PASSWORD
