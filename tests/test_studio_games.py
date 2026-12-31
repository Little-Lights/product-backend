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


def test_spelling_chat_rejects_count_request_and_publishes_on_do_it(client, db):
    _cleanup(db)
    email = f"parent-spell-{uuid4().hex[:8]}@example.com"
    user = _user(db, email)
    child = _child(db, user)
    _login(client, email)

    chat = client.post("/studio/games/chats", json={"game_slug": "spelling"})
    chat_id = chat.json()["id"]

    wrong = client.post(f"/studio/games/chats/{chat_id}/message", json={"text": "Count pineapple upto 12"})
    assert wrong.status_code == 200, wrong.text
    wrong_body = wrong.json()
    assert wrong_body["status"] != "ready"
    reply = wrong_body["messages"][-1]["text"].lower()
    assert "pineapple" in reply
    assert "count with pip" in reply
    assert "name pictured words" not in reply

    tree = client.post(f"/studio/games/chats/{chat_id}/message", json={"text": "Tree"})
    assert tree.json()["status"] == "ready"
    assert tree.json()["draft"]["words"] == ["tree"]
    assert tree.json()["preview"]

    done = client.post(f"/studio/games/chats/{chat_id}/message", json={"text": "do it"})
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "published"
    detail = client.get(f"/api/games/spelling?child_id={child.id}")
    packs = detail.json()["packs"]
    assert any("tree" in (pack.get("payload") or {}).get("words", []) for pack in packs)
    _cleanup(db)


def test_unknown_game_chat_is_rejected(client, db):
    email = f"parent-bad-{uuid4().hex[:8]}@example.com"
    _user(db, email)
    _login(client, email)
    response = client.post("/studio/games/chats", json={"game_slug": "pips-maze"})
    assert response.status_code == 400
    _ = PASSWORD


def test_studio_page_uses_game_steps_not_chat(client):
    page = client.get("/studio")
    assert page.status_code == 200
    html = page.text
    assert "1. Pick" in html
    assert "2. Details" in html
    assert "3. Review" in html
    assert "4. Publish" in html
    assert "Published games" in html
    assert "Your message" not in html
    assert "game-chat-text" not in html


def test_count_form_publishes_catalog_stop(client, db):
    _cleanup(db)
    email = f"admin-form-{uuid4().hex[:8]}@example.com"
    admin = _admin(db, email)
    child = _child(db, admin)
    _login(client, email)

    desk = client.get("/studio/games")
    assert desk.status_code == 200
    body = desk.json()
    assert body["pictured_words"]
    assert any(op["id"] == "count" for op in body["count_ops"])

    draft = client.post("/studio/games/drafts", json={"game_slug": "count-with-pip"})
    assert draft.status_code == 200, draft.text
    draft_id = draft.json()["id"]

    saved = client.put(
        f"/studio/games/drafts/{draft_id}",
        json={"op": "count", "max": 8, "title": "Count to 8"},
    )
    assert saved.status_code == 200, saved.text
    saved_body = saved.json()
    assert saved_body["status"] == "ready"
    assert saved_body["draft"]["kind"] == "stop"
    assert saved_body["draft"]["rules"]["op"] == "count"
    assert saved_body["draft"]["rules"]["max"] == 8
    assert saved_body["preview"]

    published = client.post(f"/studio/games/drafts/{draft_id}/publish", json={"scope": "catalog"})
    assert published.status_code == 200, published.text
    assert published.json()["published"]["index"] == 12

    detail = client.get(f"/api/games/count-with-pip?child_id={child.id}")
    assert detail.status_code == 200
    stops = detail.json()["stops"]
    assert len(stops) == 12
    assert stops[-1]["rules"]["max"] == 8
    _cleanup(db)


def test_parent_form_cannot_publish_catalog_but_can_publish_personal(client, db):
    _cleanup(db)
    email = f"parent-form-{uuid4().hex[:8]}@example.com"
    user = _user(db, email)
    child = _child(db, user)
    _login(client, email)

    draft = client.post("/studio/games/drafts", json={"game_slug": "count-with-pip"})
    draft_id = draft.json()["id"]
    saved = client.put(f"/studio/games/drafts/{draft_id}", json={"op": "add", "max": 6})
    assert saved.json()["status"] == "ready"
    assert saved.json()["draft"]["rules"]["op"] == "add"

    denied = client.post(f"/studio/games/drafts/{draft_id}/publish", json={"scope": "catalog"})
    assert denied.status_code == 400

    published = client.post(f"/studio/games/drafts/{draft_id}/publish", json={"scope": "personal"})
    assert published.status_code == 200, published.text

    detail = client.get(f"/api/games/count-with-pip?child_id={child.id}")
    stops = detail.json()["stops"]
    assert len(stops) == 12
    assert stops[-1]["rules"]["op"] == "add"
    catalog_stops = db.query(LearnGameStop).filter(LearnGameStop.game_slug == "count-with-pip").count()
    assert catalog_stops == 11
    _cleanup(db)


def test_spelling_form_and_bad_rhyme_are_checked(client, db):
    _cleanup(db)
    email = f"admin-form-words-{uuid4().hex[:8]}@example.com"
    admin = _admin(db, email)
    child = _child(db, admin)
    _login(client, email)

    draft = client.post("/studio/games/drafts", json={"game_slug": "spelling"})
    draft_id = draft.json()["id"]
    saved = client.put(f"/studio/games/drafts/{draft_id}", json={"words": ["cake", "sun"]})
    assert saved.status_code == 200, saved.text
    assert saved.json()["status"] == "ready"
    assert "cake" in saved.json()["draft"]["words"]

    published = client.post(f"/studio/games/drafts/{draft_id}/publish", json={"scope": "catalog"})
    assert published.status_code == 200, published.text
    detail = client.get(f"/api/games/spelling?child_id={child.id}")
    packs = detail.json()["packs"]
    assert packs
    assert "cake" in packs[0]["payload"]["words"]

    rhyme = client.post("/studio/games/drafts", json={"game_slug": "rhyme-time"})
    rhyme_id = rhyme.json()["id"]
    bad = client.put(f"/studio/games/drafts/{rhyme_id}", json={"family": "at", "words": ["cat", "hat"]})
    assert bad.json()["status"] != "ready"
    assert bad.json()["errors"]
    _cleanup(db)


def test_guess_form_shows_studio_writing(client, db, monkeypatch):
    _cleanup(db)
    email = f"parent-guess-{uuid4().hex[:8]}@example.com"
    user = _user(db, email)
    _login(client, email)

    def fake_model(game_slug, data, local):
        from studio.games import GameDraft
        return GameDraft(
            ready=True,
            kind="words",
            title="Apple picnic",
            parent_description="Guess the pictured apple from the clues.",
            words=list(local.words),
            clues={"apple": ["I grow on a tree", "I can be red or green", "You can bake me in a pie"]},
        )

    monkeypatch.setattr("studio.games._model_form_draft", fake_model)
    draft = client.post("/studio/games/drafts", json={"game_slug": "guess"})
    draft_id = draft.json()["id"]
    saved = client.put(f"/studio/games/drafts/{draft_id}", json={"words": ["apple"]})
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["status"] == "ready"
    assert body["draft"]["title"] == "Apple picnic"
    assert body["draft"]["parent_description"] == "Guess the pictured apple from the clues."
    assert body["draft"]["clues"]["apple"][0] == "I grow on a tree"
    assert body["generation"]["source"] == "ai"
    assert "clues" in body["generation"]["note"]
    _ = user
    _cleanup(db)


def test_author_can_edit_and_delete_published_game(client, db):
    _cleanup(db)
    email = f"parent-authored-{uuid4().hex[:8]}@example.com"
    user = _user(db, email)
    child = _child(db, user)
    _login(client, email)

    draft = client.post("/studio/games/drafts", json={"game_slug": "guess"})
    draft_id = draft.json()["id"]
    saved = client.put(f"/studio/games/drafts/{draft_id}", json={"words": ["apple"], "title": "Apple clues"})
    assert saved.json()["status"] == "ready"
    assert saved.json()["generation"]["source"] == "local"
    assert saved.json()["draft"]["clues"]["apple"]
    assert saved.json()["draft"]["age_range"] == "3-6"
    published = client.post(f"/studio/games/drafts/{draft_id}/publish", json={"scope": "personal"})
    assert published.status_code == 200, published.text

    desk = client.get("/studio/games")
    assert desk.status_code == 200
    rows = desk.json()["published"]
    assert len(rows) == 1
    assert rows[0]["title"] == "Apple clues"
    published_id = rows[0]["id"]

    catalog = client.get(f"/api/games/catalog?child_id={child.id}")
    authored = next(topic for topic in catalog.json()["topics"] if topic["slug"] == "authored-games")
    authored_card = next(game for game in authored["games"] if game["name"] == "Apple clues" and game["slug"] == "guess")
    assert authored_card["short_description"].startswith("Ages 3-6.")

    edited = client.patch(
        f"/studio/games/published/{published_id}",
        json={"words": ["apple", "pear"], "title": "Fruit clues"},
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["title"] == "Fruit clues"
    detail = client.get(f"/api/games/guess?child_id={child.id}")
    packs = detail.json()["packs"]
    assert any(pack["title"] == "Fruit clues" and "pear" in pack["payload"]["words"] for pack in packs)

    other = f"other-authored-{uuid4().hex[:8]}@example.com"
    _user(db, other)
    _login(client, other)
    hidden = client.get("/studio/games")
    assert hidden.json()["published"] == []
    denied = client.patch(f"/studio/games/published/{published_id}", json={"title": "Stolen", "words": ["apple"]})
    assert denied.status_code == 404
    other_catalog = client.get("/api/games/catalog")
    other_authored = next(topic for topic in other_catalog.json()["topics"] if topic["slug"] == "authored-games")
    assert other_authored["games"] == []

    _login(client, email)
    removed = client.delete(f"/studio/games/published/{published_id}")
    assert removed.status_code == 200, removed.text
    desk = client.get("/studio/games")
    assert desk.json()["published"] == []
    detail = client.get(f"/api/games/guess?child_id={child.id}")
    assert detail.json()["packs"] == []
    _ = user
    _cleanup(db)
