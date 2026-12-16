"""Phase 6: the Add sheet (note, little win, routine or reminder, appointment),
push tokens and the reminder job. Every row is made inside the test's own
throwaway database. Expo is replaced, so no real push is ever sent.
"""
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from tests.test_family import add_child, join, jpeg_bytes, profile_id, sign_in

PARENT = "parent.a@example.com"
HELPER = "helper.b@example.com"
CO_PARENT = "parent.c@example.com"
STRANGER = "stranger.x@example.com"
TOKEN = "ExponentPushToken[abcdefghijklmnop]"
TOKEN_2 = "ExponentPushToken[qrstuvwxyz012345]"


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


@pytest.fixture
def media(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "media" / "images").mkdir(parents=True)
    return tmp_path


@pytest.fixture
def expo(monkeypatch: pytest.MonkeyPatch) -> list:
    """Replace the Expo call. Tokens listed in expo.dead answer DeviceNotRegistered."""
    import utils.push_notification as push

    calls: list = []
    dead: set = set()

    def fake(messages: list) -> list:
        calls.append(messages)
        return [
            {"status": "error", "details": {"error": "DeviceNotRegistered"}} if m["to"] in dead else {"status": "ok"}
            for m in messages
        ]

    def no_network(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("a test tried to reach Expo")

    monkeypatch.setattr(push, "send_expo_push", fake)
    monkeypatch.setattr(push.requests, "post", no_network)
    calls.append(dead)  # calls[0] is the dead-token set
    return calls


def setup(make: Any, codes: list, db_factory: Any) -> tuple:
    parent = sign_in(make, codes, PARENT)
    child_id = add_child(db_factory, profile_id(parent))
    return parent, child_id


def user_id(db_factory: Any, email: str) -> int:
    from db.models import User

    db = db_factory()
    found: Any = db.query(User).filter(User.email == email).first()
    db.close()
    return found.id


# ---------- notes and little wins ----------

def test_note_create_returns_full_object_and_lists(make: Any, codes: list, db_factory: Any) -> None:
    parent, child_id = setup(make, codes, db_factory)
    created = parent.post("/api/notes", json={"child_id": child_id, "body": "  Slept well  ", "tag": "Sleep"})
    assert created.status_code == 201
    note = created.json()
    assert note["body"] == "Slept well" and note["kind"] == "note" and note["tag"] == "Sleep"
    assert note["author"]["user_id"] == user_id(db_factory, PARENT) and note["author"]["name"] == "Parent"
    assert note["visible_to_family"] is True and note["photo_url"] is None and note["created_at"]
    win = parent.post("/api/notes", json={"child_id": child_id, "kind": "win", "body": "Put socks on", "happened_on": "2026-12-12"})
    assert win.status_code == 201 and win.json()["happened_on"] == "2026-12-12"
    listed = parent.get(f"/api/notes/children/{child_id}").json()["notes"]
    assert [n["id"] for n in listed] == [win.json()["id"], note["id"]]
    wins = parent.get(f"/api/notes/children/{child_id}", params={"kind": "win"}).json()["notes"]
    assert [n["kind"] for n in wins] == ["win"]
    assert parent.get(f"/api/notes/children/{child_id}", params={"kind": "x"}).json()["code"] == "bad_kind"
    assert parent.get(f"/api/notes/{note['id']}").json() == note


def test_note_errors(make: Any, codes: list, db_factory: Any) -> None:
    parent, child_id = setup(make, codes, db_factory)
    assert parent.post("/api/notes", json={"child_id": child_id, "body": ""}).status_code == 422
    assert parent.post("/api/notes", json={"child_id": child_id, "body": "x", "kind": "streak"}).status_code == 422
    assert parent.post("/api/notes", json={"child_id": 999, "body": "x"}).json()["code"] == "child_not_found"
    assert parent.post("/api/notes", json={"child_id": child_id, "body": "x", "skill_id": 999}).json()["code"] == "skill_not_found"
    assert parent.post("/api/notes", json={"child_id": child_id, "body": "x", "day_item_id": 999}).json()["code"] == "day_item_not_found"
    note = parent.post("/api/notes", json={"child_id": child_id, "body": "x"}).json()
    assert parent.patch(f"/api/notes/{note['id']}", json={}).json()["code"] == "nothing_to_change"
    assert parent.patch(f"/api/notes/{note['id']}", json={"body": None}).json()["code"] == "body_required"
    assert parent.get("/api/notes/999").status_code == 404
    assert make().post("/api/notes", json={"child_id": child_id, "body": "x"}).status_code == 401


def test_note_links_to_lesson(make: Any, codes: list, db_factory: Any) -> None:
    from db.models import Category, Skill

    parent, child_id = setup(make, codes, db_factory)
    db = db_factory()
    cat = Category(name="Dressing", description="Clothes")
    db.add(cat)
    db.flush()
    skill: Any = Skill(category_id=cat.id, title="Socks on", overview="Put socks on")
    db.add(skill)
    db.commit()
    skill_id = skill.id
    db.close()
    note = parent.post("/api/notes", json={"child_id": child_id, "body": "Did the left one", "skill_id": skill_id}).json()
    assert note["skill_id"] == skill_id and note["skill_title"] == "Socks on"
    by_lesson = parent.get(f"/api/notes/children/{child_id}", params={"skill_id": skill_id}).json()["notes"]
    assert [n["id"] for n in by_lesson] == [note["id"]]


def test_note_visibility_and_who_can_change(make: Any, codes: list, db_factory: Any) -> None:
    parent, child_id = setup(make, codes, db_factory)
    helper, _ = join(make, codes, db_factory, parent, HELPER, role="GUARDIAN")
    private = parent.post("/api/notes", json={"child_id": child_id, "body": "Only us", "visible_to_family": False}).json()
    shared = parent.post("/api/notes", json={"child_id": child_id, "body": "For all"}).json()
    mine = helper.post("/api/notes", json={"child_id": child_id, "body": "From helper", "visible_to_family": False})
    assert mine.status_code == 201
    seen = {n["id"] for n in helper.get(f"/api/notes/children/{child_id}").json()["notes"]}
    assert seen == {shared["id"], mine.json()["id"]}
    assert helper.get(f"/api/notes/{private['id']}").status_code == 404
    # The parent sees everything, including the helper's private note, and may edit or delete it.
    assert len(parent.get(f"/api/notes/children/{child_id}").json()["notes"]) == 3
    # The helper can see the shared note but not change it.
    refused = helper.patch(f"/api/notes/{shared['id']}", json={"body": "changed"})
    assert refused.status_code == 403 and refused.json()["code"] == "not_your_note"
    assert helper.delete(f"/api/notes/{shared['id']}").status_code == 403
    assert helper.patch(f"/api/notes/{mine.json()['id']}", json={"body": "Edited"}).json()["body"] == "Edited"
    assert parent.delete(f"/api/notes/{mine.json()['id']}").status_code == 200
    assert parent.get(f"/api/notes/{mine.json()['id']}").status_code == 404


def test_note_other_family_cannot_see_or_write(make: Any, codes: list, db_factory: Any) -> None:
    parent, child_id = setup(make, codes, db_factory)
    note = parent.post("/api/notes", json={"child_id": child_id, "body": "Ours"}).json()
    stranger = sign_in(make, codes, STRANGER)
    assert stranger.post("/api/notes", json={"child_id": child_id, "body": "x"}).status_code == 404
    assert stranger.get(f"/api/notes/children/{child_id}").status_code == 404
    assert stranger.get(f"/api/notes/{note['id']}").status_code == 404
    assert stranger.patch(f"/api/notes/{note['id']}", json={"body": "x"}).status_code == 404
    assert stranger.delete(f"/api/notes/{note['id']}").status_code == 404


def test_win_photo_upload_and_remove(make: Any, codes: list, db_factory: Any, media: Path) -> None:
    parent, child_id = setup(make, codes, db_factory)
    win = parent.post("/api/notes", json={"child_id": child_id, "kind": "win", "body": "Brushed teeth"}).json()
    files = {"photo_file": ("win.jpg", jpeg_bytes(), "image/jpeg")}
    response = parent.post(f"/api/notes/{win['id']}/photo", files=files)
    assert response.status_code == 200 and response.json()["photo_url"]
    assert len(list((media / "media" / "images").iterdir())) == 1
    bad = parent.post(f"/api/notes/{win['id']}/photo", files={"photo_file": ("x.txt", b"hello", "text/plain")})
    assert bad.status_code in (400, 415)
    assert parent.delete(f"/api/notes/{win['id']}/photo").json()["photo_url"] is None
    assert list((media / "media" / "images").iterdir()) == []


# ---------- routines ----------

def routine_body(child_id: int) -> dict:
    return {
        "child_id": child_id,
        "name": "Morning",
        "pic": "sun",
        "steps": [{"text": "Wake up", "say": "Good morning"}, {"text": "Brush teeth", "pic": "tooth"}],
    }


def test_routine_crud_and_steps(make: Any, codes: list, db_factory: Any) -> None:
    parent, child_id = setup(make, codes, db_factory)
    created = parent.post("/api/routine", json=routine_body(child_id))
    assert created.status_code == 201
    routine = created.json()
    assert [s["text"] for s in routine["steps"]] == ["Wake up", "Brush teeth"]
    assert [s["position"] for s in routine["steps"]] == [0, 1] and routine["coins"] == 0
    first, second = routine["steps"]
    replaced = parent.put(
        f"/api/routine/{routine['id']}/steps",
        json={"steps": [{"id": second["id"], "text": "Brush teeth"}, {"text": "Get dressed"}]},
    ).json()
    assert [s["text"] for s in replaced["steps"]] == ["Brush teeth", "Get dressed"]
    assert replaced["steps"][0]["id"] == second["id"]
    assert parent.put(f"/api/routine/{routine['id']}/steps", json={"steps": [{"id": first["id"], "text": "x"}]}).json()["code"] == "bad_step_id"
    assert parent.patch(f"/api/routine/{routine['id']}", json={"name": "School morning"}).json()["name"] == "School morning"
    assert parent.patch(f"/api/routine/{routine['id']}", json={}).json()["code"] == "nothing_to_change"
    listed = parent.get(f"/api/routine/children/{child_id}").json()["routines"]
    assert [r["name"] for r in listed] == ["School morning"]
    assert parent.get(f"/api/routine/{routine['id']}").json()["steps"][1]["text"] == "Get dressed"
    assert parent.delete(f"/api/routine/{routine['id']}").status_code == 200
    assert parent.get(f"/api/routine/{routine['id']}").status_code == 404
    assert parent.post("/api/routine", json={**routine_body(child_id), "name": ""}).status_code == 422
    assert parent.post("/api/routine", json={**routine_body(999)}).status_code == 404


def test_routine_permissions(make: Any, codes: list, db_factory: Any) -> None:
    parent, child_id = setup(make, codes, db_factory)
    helper, _ = join(make, codes, db_factory, parent, HELPER, role="GUARDIAN")
    stranger = sign_in(make, codes, STRANGER)
    routine = parent.post("/api/routine", json=routine_body(child_id)).json()
    assert helper.get(f"/api/routine/children/{child_id}").status_code == 200
    assert helper.post("/api/routine", json=routine_body(child_id)).status_code == 403
    assert helper.patch(f"/api/routine/{routine['id']}", json={"name": "x"}).status_code == 403
    assert helper.delete(f"/api/routine/{routine['id']}").status_code == 403
    assert stranger.get(f"/api/routine/{routine['id']}").status_code == 404
    assert stranger.get(f"/api/routine/children/{child_id}").status_code == 404
    assert stranger.post("/api/routine", json=routine_body(child_id)).status_code == 404


def test_step_photo(make: Any, codes: list, db_factory: Any, media: Path) -> None:
    parent, child_id = setup(make, codes, db_factory)
    helper, _ = join(make, codes, db_factory, parent, HELPER, role="GUARDIAN")
    routine = parent.post("/api/routine", json=routine_body(child_id)).json()
    step_id = routine["steps"][0]["id"]
    files = {"photo_file": ("step.jpg", jpeg_bytes(), "image/jpeg")}
    assert helper.post(f"/api/routine/steps/{step_id}/photo", files=files).status_code == 403
    response = parent.post(f"/api/routine/steps/{step_id}/photo", files=files)
    assert response.status_code == 200 and response.json()["photo_url"]
    assert parent.post("/api/routine/steps/999/photo", files=files).status_code == 404
    # Removing the step from the routine deletes its photo file too.
    parent.put(f"/api/routine/{routine['id']}/steps", json={"steps": [{"text": "Only step"}]})
    assert list((media / "media" / "images").iterdir()) == []


# ---------- day items: routine time, reminder, appointment ----------

def appointment_body(child_id: int, **extra: Any) -> dict:
    return {
        "child_id": child_id, "kind": "APPOINTMENT", "title": "Speech therapy", "on_date": "2026-12-20",
        "time_local": "10:30", "timezone": "Asia/Kolkata", "location": "Sunrise Clinic", "with_name": "Dr Rao",
        "notes": "Bring the word cards", "remind": True, "remind_before_min": 60, **extra,
    }


def test_appointment_and_reminder_create_and_change(make: Any, codes: list, db_factory: Any) -> None:
    parent, child_id = setup(make, codes, db_factory)
    created = parent.post("/api/routine/day-items", json=appointment_body(child_id))
    assert created.status_code == 201
    item = created.json()
    assert item["location"] == "Sunrise Clinic" and item["with_name"] == "Dr Rao" and item["remind_before_min"] == 60
    assert item["who"] == [] and item["paused"] is False
    reminder = parent.post("/api/routine/day-items", json={
        "child_id": child_id, "kind": "REMINDER", "title": "Medicine", "days": ["Fri", "Mon"],
        "time_local": "08:00", "timezone": "Asia/Kolkata", "remind": True,
    }).json()
    assert reminder["days"] == ["Mon", "Fri"] and reminder["remind_before_min"] == 0
    routine = parent.post("/api/routine", json=routine_body(child_id)).json()
    on_day = parent.post("/api/routine/day-items", json={
        "child_id": child_id, "kind": "ROUTINE", "title": "Morning", "routine_id": routine["id"],
        "days": ["Mon"], "time_local": "07:00", "timezone": "Asia/Kolkata",
    })
    assert on_day.status_code == 201
    items = parent.get(f"/api/routine/day-items/children/{child_id}").json()["items"]
    assert len(items) == 3
    only = parent.get(f"/api/routine/day-items/children/{child_id}", params={"kind": "APPOINTMENT"}).json()["items"]
    assert [i["id"] for i in only] == [item["id"]]
    changed = parent.patch(f"/api/routine/day-items/{item['id']}", json={"time_local": "11:00", "paused": True}).json()
    assert changed["time_local"] == "11:00" and changed["paused"] is True
    assert parent.get(f"/api/routine/day-items/{item['id']}").json()["time_local"] == "11:00"
    assert parent.delete(f"/api/routine/day-items/{item['id']}").status_code == 200
    assert parent.get(f"/api/routine/day-items/{item['id']}").status_code == 404
    # Deleting the routine removes its day item.
    parent.delete(f"/api/routine/{routine['id']}")
    assert parent.get(f"/api/routine/day-items/{on_day.json()['id']}").status_code == 404


def test_day_item_errors(make: Any, codes: list, db_factory: Any) -> None:
    parent, child_id = setup(make, codes, db_factory)
    post = lambda body: parent.post("/api/routine/day-items", json=body)  # noqa: E731
    assert post(appointment_body(child_id, time_local="25:00")).status_code == 422
    assert post(appointment_body(child_id, timezone="Mars/Base")).status_code == 422
    assert post(appointment_body(child_id, kind="LATER")).status_code == 422
    assert post({**appointment_body(child_id), "days": ["Funday"]}).status_code == 422
    assert post(appointment_body(child_id, on_date=None)).json()["code"] == "date_required"
    reminder = {"child_id": child_id, "kind": "REMINDER", "title": "x", "time_local": "08:00", "timezone": "UTC"}
    assert post(reminder).json()["code"] == "days_required"
    assert post({**reminder, "kind": "ROUTINE", "days": ["Mon"]}).json()["code"] == "routine_not_found"
    assert post({**reminder, "days": ["Mon"], "routine_id": 1}).json()["code"] == "routine_not_allowed"
    assert post(appointment_body(child_id, who=[999])).json()["code"] == "who_not_in_family"
    assert post(appointment_body(999)).status_code == 404
    item = post(appointment_body(child_id)).json()
    assert parent.patch(f"/api/routine/day-items/{item['id']}", json={}).json()["code"] == "nothing_to_change"
    assert parent.patch(f"/api/routine/day-items/{item['id']}", json={"on_date": None}).json()["code"] == "date_required"
    assert parent.patch(f"/api/routine/day-items/{item['id']}", json={"title": None}).json()["code"] == "field_required"
    assert parent.get("/api/routine/day-items/999").status_code == 404


def test_day_item_permissions(make: Any, codes: list, db_factory: Any) -> None:
    parent, child_id = setup(make, codes, db_factory)
    helper, _ = join(make, codes, db_factory, parent, HELPER, role="GUARDIAN")
    stranger = sign_in(make, codes, STRANGER)
    item = parent.post("/api/routine/day-items", json=appointment_body(child_id, who=[user_id(db_factory, HELPER)]))
    assert item.status_code == 201
    item_id = item.json()["id"]
    assert helper.get(f"/api/routine/day-items/{item_id}").status_code == 200
    assert helper.post("/api/routine/day-items", json=appointment_body(child_id)).status_code == 403
    assert helper.patch(f"/api/routine/day-items/{item_id}", json={"title": "x"}).status_code == 403
    assert helper.delete(f"/api/routine/day-items/{item_id}").status_code == 403
    for response in (
        stranger.get(f"/api/routine/day-items/{item_id}"),
        stranger.get(f"/api/routine/day-items/children/{child_id}"),
        stranger.post("/api/routine/day-items", json=appointment_body(child_id)),
    ):
        assert response.status_code == 404


# ---------- child mode ----------

def test_child_mode_reads_routines_only(make: Any, codes: list, db_factory: Any) -> None:
    parent, child_id = setup(make, codes, db_factory)
    sibling = add_child(db_factory, profile_id(parent), name="Leo")
    routine = parent.post("/api/routine", json=routine_body(child_id)).json()
    note = parent.post("/api/notes", json={"child_id": child_id, "body": "Grown-up only"}).json()
    item = parent.post("/api/routine/day-items", json=appointment_body(child_id)).json()
    parent.post("/api/auth/child-pin", json={"pin": "2468"})
    assert parent.post("/api/auth/child-mode", json={"child_id": child_id}).status_code == 200
    allowed = parent.get(f"/api/routine/children/{child_id}")
    assert allowed.status_code == 200 and allowed.json()["routines"][0]["id"] == routine["id"]
    refused = [
        parent.get(f"/api/routine/children/{sibling}"),
        parent.get(f"/api/routine/{routine['id']}"),
        parent.get(f"/api/notes/children/{child_id}"),
        parent.get(f"/api/notes/{note['id']}"),
        parent.post("/api/notes", json={"child_id": child_id, "body": "x"}),
        parent.get(f"/api/routine/day-items/children/{child_id}"),
        parent.get(f"/api/routine/day-items/{item['id']}"),
        parent.post("/api/push/tokens", json={"token": TOKEN}),
    ]
    for response in refused:
        assert response.status_code == 403 and response.json()["code"] == "child_mode"
    assert parent.post("/api/auth/child-mode/exit", json={"pin": "2468"}).status_code == 200
    assert parent.get(f"/api/notes/{note['id']}").status_code == 200


# ---------- push tokens ----------

def test_push_token_register_and_unregister(make: Any, codes: list, db_factory: Any) -> None:
    from db.models import PushToken

    parent = sign_in(make, codes, PARENT)
    first = parent.post("/api/push/tokens", json={"token": TOKEN, "device_id": "phone-1", "platform": "android"})
    assert first.status_code == 201 and first.json()["token"] == TOKEN
    again = parent.post("/api/push/tokens", json={"token": TOKEN, "device_id": "phone-1", "platform": "android"})
    assert again.status_code == 200 and again.json()["id"] == first.json()["id"]
    # A new token for the same device replaces the old one.
    assert parent.post("/api/push/tokens", json={"token": TOKEN_2, "device_id": "phone-1"}).status_code == 201
    db = db_factory()
    assert [t.token for t in db.query(PushToken).all()] == [TOKEN_2]
    db.close()
    assert parent.post("/api/push/tokens", json={"token": "not-an-expo-token"}).json()["code"] == "bad_push_token"
    other = sign_in(make, codes, STRANGER)
    assert other.request("DELETE", "/api/push/tokens", json={"token": TOKEN_2}).status_code == 404
    assert parent.request("DELETE", "/api/push/tokens", json={"token": TOKEN_2}).status_code == 200
    assert parent.request("DELETE", "/api/push/tokens", json={"token": TOKEN_2}).status_code == 404
    assert make().post("/api/push/tokens", json={"token": TOKEN}).status_code == 401


# ---------- the reminder job ----------

def add_due_appointment(parent: TestClient, child_id: int, **extra: Any) -> dict:
    # 10:30 in Kolkata minus 60 minutes = 09:30 IST = 04:00 UTC on 2026-12-20.
    response = parent.post("/api/routine/day-items", json=appointment_body(child_id, **extra))
    assert response.status_code == 201
    return response.json()


def run(db_factory: Any, when: datetime) -> dict:
    from utils.reminders import run_reminders

    db = db_factory()
    try:
        return run_reminders(db, now_utc=when)
    finally:
        db.close()


def test_due_reminder_is_sent_once(make: Any, codes: list, db_factory: Any, expo: list) -> None:
    parent, child_id = setup(make, codes, db_factory)
    parent.post("/api/push/tokens", json={"token": TOKEN})
    item = add_due_appointment(parent, child_id)
    assert run(db_factory, datetime(2026, 12, 20, 3, 59))["due"] == 0
    first = run(db_factory, datetime(2026, 12, 20, 4, 2))
    assert first["sent"] == 1 and len(expo) == 2
    message = expo[1][0]
    assert message["to"] == TOKEN and message["data"] == {"day_item_id": item["id"], "kind": "APPOINTMENT"}
    assert "Speech therapy" in message["body"] and "Sunrise Clinic" in message["body"]
    second = run(db_factory, datetime(2026, 12, 20, 4, 10))
    assert second["sent"] == 0 and second["already_sent"] == 1 and len(expo) == 2


def test_weekly_reminder_paused_and_who(make: Any, codes: list, db_factory: Any, expo: list) -> None:
    parent, child_id = setup(make, codes, db_factory)
    co_parent, _ = join(make, codes, db_factory, parent, CO_PARENT, role="PARENT")
    parent.post("/api/push/tokens", json={"token": TOKEN})
    co_parent.post("/api/push/tokens", json={"token": TOKEN_2})
    # 2026-12-21 is a Monday. 08:00 IST = 02:30 UTC. Sent to the co-parent only.
    weekly = parent.post("/api/routine/day-items", json={
        "child_id": child_id, "kind": "REMINDER", "title": "Medicine", "days": ["Mon"], "time_local": "08:00",
        "timezone": "Asia/Kolkata", "remind": True, "who": [user_id(db_factory, CO_PARENT)],
    }).json()
    assert run(db_factory, datetime(2026, 12, 20, 2, 31))["due"] == 0  # Sunday
    assert run(db_factory, datetime(2026, 12, 21, 2, 31))["sent"] == 1
    assert [m["to"] for m in expo[1]] == [TOKEN_2]
    parent.patch(f"/api/routine/day-items/{weekly['id']}", json={"paused": True})
    assert run(db_factory, datetime(2026, 12, 28, 2, 31))["due"] == 0


def test_invalid_token_is_disabled(make: Any, codes: list, db_factory: Any, expo: list) -> None:
    from db.models import PushToken

    parent, child_id = setup(make, codes, db_factory)
    parent.post("/api/push/tokens", json={"token": TOKEN})
    parent.post("/api/push/tokens", json={"token": TOKEN_2, "device_id": "tablet"})
    expo[0].add(TOKEN)
    add_due_appointment(parent, child_id)
    result = run(db_factory, datetime(2026, 12, 20, 4, 1))
    assert result["sent"] == 1 and result["tokens_disabled"] == 1
    db = db_factory()
    dead: Any = db.query(PushToken).filter(PushToken.token == TOKEN).first()
    assert dead.disabled_at is not None
    db.close()
    # The next reminder skips the dead token.
    add_due_appointment(parent, child_id, on_date="2026-12-21")
    run(db_factory, datetime(2026, 12, 21, 4, 1))
    assert [m["to"] for m in expo[-1]] == [TOKEN_2]


def test_reminder_without_device_sends_nothing(make: Any, codes: list, db_factory: Any, expo: list) -> None:
    parent, child_id = setup(make, codes, db_factory)
    add_due_appointment(parent, child_id)
    result = run(db_factory, datetime(2026, 12, 20, 4, 1))
    assert result["no_device"] == 1 and len(expo) == 1


def test_job_endpoint_needs_token(make: Any, codes: list, db_factory: Any, expo: list, monkeypatch: pytest.MonkeyPatch) -> None:
    client = make()
    monkeypatch.delenv("REMINDER_JOB_TOKEN", raising=False)
    assert client.post("/api/push/reminders/run").json()["code"] == "job_disabled"
    secret = "j" * 40
    monkeypatch.setenv("REMINDER_JOB_TOKEN", secret)
    assert client.post("/api/push/reminders/run").status_code == 403
    assert client.post("/api/push/reminders/run", headers={"X-Job-Token": "wrong"}).status_code == 403
    ok = client.post("/api/push/reminders/run", headers={"X-Job-Token": secret})
    assert ok.status_code == 200 and ok.json()["sent"] == 0
