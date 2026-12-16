"""Phase 4: child profile fields, the family PIN and child mode.

Emails are mocked (conftest outbox plus the fakes below); nothing is sent.
"""
from collections.abc import Iterator
from datetime import datetime, timedelta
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
def pin_codes(monkeypatch: pytest.MonkeyPatch) -> list:
    import routers.child_mode as child_mode

    sent: list = []

    def fake(to_email: str, code: str) -> bool:
        sent.append((to_email, code))
        return True

    monkeypatch.setattr(child_mode, "send_pin_reset_code_email", fake)
    return sent


def family(make: Any, codes: list, db_factory: Any, pin: str = "2468") -> tuple:
    parent = sign_in(make, codes, PARENT)
    child_id = add_child(db_factory, profile_id(parent))
    if pin:
        assert parent.post("/api/auth/child-pin", json={"pin": pin}).status_code == 201
    return parent, child_id


def unlock_wait(db_factory: Any) -> None:
    from db.models import RateLimit

    db = db_factory()
    db.query(RateLimit).filter(RateLimit.key.like("child_pin:fail:%")).update(
        {"locked_until": datetime.now() - timedelta(seconds=1)}, synchronize_session=False
    )
    db.commit()
    db.close()


# ---------- children ----------

def test_add_child_with_profile_fields_and_old_shape(make: Any, codes: list) -> None:
    parent = sign_in(make, codes, PARENT)
    old = parent.post("/api/child/", json={"name": "Leo"})
    assert old.status_code == 201
    for key in ("id", "profile_id", "name", "gender", "birth_date", "age", "points", "avatar_url", "access"):
        assert key in old.json()
    body = {
        "name": "Aarav", "birth_date": "2020-03-01", "pronouns": "he/him", "calls_you": "Mama",
        "story": ["Autism"], "story_note": "Loves trains", "loves": ["Trains", "Music"],
        "communication": ["A few words"], "communication_note": None,
    }
    response = parent.post("/api/child/", json=body)
    assert response.status_code == 201, response.text
    child = response.json()
    assert child["pronouns"] == "he/him" and child["calls_you"] == "Mama"
    assert child["loves"] == ["Trains", "Music"] and child["story_note"] == "Loves trains"
    listed = parent.get("/api/child/").json()["children"]
    assert [c["name"] for c in listed] == ["Leo", "Aarav"] and listed[1]["communication"] == ["A few words"]


def test_edit_child_details(make: Any, codes: list, db_factory: Any) -> None:
    parent, child_id = family(make, codes, db_factory, pin="")
    response = parent.patch(f"/api/child/{child_id}/details", json={"loves": ["Dancing"], "pronouns": "she/her"})
    assert response.status_code == 200
    assert response.json()["loves"] == ["Dancing"] and response.json()["pronouns"] == "she/her"
    response = parent.patch(f"/api/child/{child_id}/details", json={"pronouns": None})
    assert response.json()["pronouns"] is None and response.json()["loves"] == ["Dancing"]
    assert parent.patch(f"/api/child/{child_id}/details", json={}).json()["code"] == "nothing_to_change"
    assert parent.patch(f"/api/child/{child_id}/details", json={"name": None}).json()["code"] == "name_required"
    assert parent.patch(f"/api/child/{child_id}/details", json={"loves": ["x" * 61]}).status_code == 422
    assert parent.patch("/api/child/9999/details", json={"loves": []}).status_code == 404
    assert parent.get(f"/api/child/{child_id}").json()["loves"] == ["Dancing"]
    old = parent.patch(f"/api/child/{child_id}", data={"name": "Mia"})
    assert old.status_code == 200 and old.json()["name"] == "Mia"


def test_edit_child_details_permissions(make: Any, codes: list, db_factory: Any) -> None:
    parent, child_id = family(make, codes, db_factory, pin="")
    helper, _ = join(make, codes, db_factory, parent, HELPER, role="GUARDIAN")
    assert helper.patch(f"/api/child/{child_id}/details", json={"loves": ["x"]}).status_code == 403
    stranger = sign_in(make, codes, STRANGER)
    assert stranger.patch(f"/api/child/{child_id}/details", json={"loves": ["x"]}).status_code == 404


# ---------- PIN ----------

def test_set_pin_once_and_status(make: Any, codes: list, db_factory: Any) -> None:
    parent, child_id = family(make, codes, db_factory, pin="")
    status = parent.get("/api/auth/child-pin").json()
    assert status["pin_set"] is False and status["locked"] is False
    for bad in ("123", "12345", "12a4", ""):
        response = parent.post("/api/auth/child-pin", json={"pin": bad})
        assert response.status_code == 400 and response.json()["code"] == "pin_format"
    assert parent.post("/api/auth/child-pin", json={"pin": "1357", "child_id": child_id}).status_code == 201
    assert parent.get("/api/auth/child-pin", params={"child_id": child_id}).json()["pin_set"] is True
    again = parent.post("/api/auth/child-pin", json={"pin": "2468"})
    assert again.status_code == 409 and again.json()["code"] == "pin_already_set"


def test_pin_is_hashed(make: Any, codes: list, db_factory: Any) -> None:
    from db.models import ChildModePin

    family(make, codes, db_factory, pin="2468")
    db = db_factory()
    row = db.query(ChildModePin).one()
    assert "2468" not in row.pin_hash and row.pin_hash.startswith("$2")
    db.close()


def test_pin_is_shared_by_the_family(make: Any, codes: list, db_factory: Any) -> None:
    parent, child_id = family(make, codes, db_factory)
    helper, _ = join(make, codes, db_factory, parent, HELPER, role="GUARDIAN")
    status = helper.get("/api/auth/child-pin", params={"child_id": child_id}).json()
    assert status["pin_set"] is True
    assert helper.post("/api/auth/child-pin/verify", json={"pin": "2468", "child_id": child_id}).status_code == 200
    assert helper.post("/api/auth/child-mode", json={"child_id": child_id}).status_code == 200
    assert helper.post("/api/auth/child-mode/exit", json={"pin": "2468"}).status_code == 200


def test_cross_family_pin_and_child_mode(make: Any, codes: list, db_factory: Any) -> None:
    _, child_id = family(make, codes, db_factory)
    stranger = sign_in(make, codes, STRANGER)
    assert stranger.get("/api/auth/child-pin", params={"child_id": child_id}).status_code == 404
    assert stranger.post("/api/auth/child-pin", json={"pin": "1111", "child_id": child_id}).status_code == 404
    assert stranger.post("/api/auth/child-pin/verify", json={"pin": "2468", "child_id": child_id}).status_code == 404
    response = stranger.post("/api/auth/child-pin/change", json={"current_pin": "2468", "new_pin": "1111", "child_id": child_id})
    assert response.status_code == 404
    assert stranger.post("/api/auth/child-mode", json={"child_id": child_id}).status_code == 404
    assert stranger.post("/api/auth/child-pin/forgot/start", json={"child_id": child_id}).status_code == 404
    # The stranger's own family has no PIN, and theirs is separate.
    assert stranger.get("/api/auth/child-pin").json()["pin_set"] is False


def test_wrong_pin_lockout_survives_a_new_session(make: Any, codes: list, db_factory: Any) -> None:
    parent, child_id = family(make, codes, db_factory)
    for left in (4, 3, 2, 1):
        response = parent.post("/api/auth/child-pin/verify", json={"pin": "0000"})
        assert response.status_code == 400
        assert response.json() == {"detail": "That's not it. Try again.", "code": "wrong_pin", "tries_left": left}
    response = parent.post("/api/auth/child-pin/verify", json={"pin": "0000"})
    assert response.status_code == 429 and response.json()["code"] == "pin_locked"
    assert 25 <= response.json()["retry_after_seconds"] <= 30 and response.json()["locked_until"]
    # Even the right PIN waits, and a new session (or a restart) sees the same wait.
    assert parent.post("/api/auth/child-pin/verify", json={"pin": "2468"}).json()["code"] == "pin_locked"
    from db.models import RateLimit

    db = db_factory()
    stored = db.query(RateLimit).filter(RateLimit.key.like("child_pin:fail:%")).one()
    assert stored.locked_until > datetime.now()
    db.close()
    assert parent.get("/api/auth/child-pin").json()["locked"] is True
    unlock_wait(db_factory)
    for _ in range(5):
        parent.post("/api/auth/child-pin/verify", json={"pin": "0000"})
    second = parent.post("/api/auth/child-pin/verify", json={"pin": "0000"}).json()
    assert second["code"] == "pin_locked" and 55 <= second["retry_after_seconds"] <= 60
    unlock_wait(db_factory)
    assert parent.post("/api/auth/child-pin/verify", json={"pin": "2468"}).status_code == 200


def test_verify_without_pin(make: Any, codes: list, db_factory: Any) -> None:
    parent, _ = family(make, codes, db_factory, pin="")
    response = parent.post("/api/auth/child-pin/verify", json={"pin": "1234"})
    assert response.status_code == 409 and response.json()["code"] == "pin_not_set"


def test_change_pin(make: Any, codes: list, db_factory: Any) -> None:
    parent, _ = family(make, codes, db_factory)
    wrong = parent.post("/api/auth/child-pin/change", json={"current_pin": "1111", "new_pin": "9999"})
    assert wrong.status_code == 400 and wrong.json()["tries_left"] == 4
    same = parent.post("/api/auth/child-pin/change", json={"current_pin": "2468", "new_pin": "2468"})
    assert same.json()["code"] == "same_pin"
    bad = parent.post("/api/auth/child-pin/change", json={"current_pin": "2468", "new_pin": "99"})
    assert bad.json()["code"] == "pin_format"
    assert parent.post("/api/auth/child-pin/change", json={"current_pin": "2468", "new_pin": "9999"}).status_code == 200
    assert parent.post("/api/auth/child-pin/verify", json={"pin": "9999"}).status_code == 200
    assert parent.post("/api/auth/child-pin/verify", json={"pin": "2468"}).json()["code"] == "wrong_pin"


def test_forgot_pin_with_email_code(make: Any, codes: list, db_factory: Any, pin_codes: list) -> None:
    parent, child_id = family(make, codes, db_factory)
    for _ in range(5):
        parent.post("/api/auth/child-pin/verify", json={"pin": "0000"})
    response = parent.post("/api/auth/child-pin/forgot/start", json={})
    assert response.status_code == 202 and response.json()["resend_after_seconds"] == 60
    assert pin_codes[-1][0] == PARENT
    soon = parent.post("/api/auth/child-pin/forgot/start", json={})
    assert soon.status_code == 429 and soon.json()["code"] == "resend_too_soon"
    code = pin_codes[-1][1]
    wrong = "000000" if code != "000000" else "111111"
    response = parent.post("/api/auth/child-pin/forgot/verify", json={"code": wrong})
    assert response.json()["code"] == "wrong_code" and response.json()["attempts_left"] == 4
    assert parent.post("/api/auth/child-pin/forgot/verify", json={"code": code}).status_code == 200
    assert parent.post("/api/auth/child-pin/forgot/reset", json={"code": code, "new_pin": "12"}).json()["code"] == "pin_format"
    response = parent.post("/api/auth/child-pin/forgot/reset", json={"code": code, "new_pin": "4321"})
    assert response.status_code == 200 and response.json()["locked"] is False
    assert parent.post("/api/auth/child-pin/verify", json={"pin": "4321"}).status_code == 200
    used = parent.post("/api/auth/child-pin/forgot/reset", json={"code": code, "new_pin": "5555"})
    assert used.json()["code"] == "no_code"


def test_pin_reset_code_cannot_sign_in_and_sign_in_code_cannot_reset(
    make: Any, codes: list, db_factory: Any, pin_codes: list
) -> None:
    parent, _ = family(make, codes, db_factory)
    parent.post("/api/auth/child-pin/forgot/start", json={})
    reset_code = pin_codes[-1][1]
    from db.models import VerificationOTP

    db = db_factory()
    db.query(VerificationOTP).filter(VerificationOTP.purpose == "sign_in").update(
        {"created_at": datetime.now() - timedelta(minutes=2)}, synchronize_session=False
    )
    db.commit()
    db.close()
    fresh = make()
    assert fresh.post("/api/auth/email/start", json={"email": PARENT}).status_code == 202
    sign_in_code = [c for to, c in codes if to == PARENT][-1]
    if reset_code != sign_in_code:
        response = fresh.post("/api/auth/email/verify", json={"email": PARENT, "code": reset_code})
        assert response.status_code == 400 and response.json()["code"] == "wrong_code"
        response = parent.post("/api/auth/child-pin/forgot/reset", json={"code": sign_in_code, "new_pin": "1111"})
        assert response.json()["code"] == "wrong_code"


def test_forgot_code_expired_and_too_many(make: Any, codes: list, db_factory: Any, pin_codes: list) -> None:
    from db.models import VerificationOTP

    parent, _ = family(make, codes, db_factory)
    assert parent.post("/api/auth/child-pin/forgot/verify", json={"code": "123456"}).json()["code"] == "no_code"
    parent.post("/api/auth/child-pin/forgot/start", json={})
    code = pin_codes[-1][1]
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(4):
        parent.post("/api/auth/child-pin/forgot/verify", json={"code": wrong})
    assert parent.post("/api/auth/child-pin/forgot/verify", json={"code": wrong}).json()["code"] == "too_many_attempts"
    db = db_factory()
    db.query(VerificationOTP).filter(VerificationOTP.purpose == "child_pin_reset").update(
        {"attempts": 0, "expires_at": datetime.now() - timedelta(seconds=1)}, synchronize_session=False
    )
    db.commit()
    db.close()
    assert parent.post("/api/auth/child-pin/forgot/verify", json={"code": code}).json()["code"] == "code_expired"


# ---------- child mode ----------

def test_enter_needs_a_pin_but_no_pin_to_enter(make: Any, codes: list, db_factory: Any) -> None:
    parent, child_id = family(make, codes, db_factory, pin="")
    response = parent.post("/api/auth/child-mode", json={"child_id": child_id})
    assert response.status_code == 409 and response.json()["code"] == "pin_not_set"
    parent.post("/api/auth/child-pin", json={"pin": "2468", "child_id": child_id})
    response = parent.post("/api/auth/child-mode", json={"child_id": child_id})
    assert response.status_code == 200
    body = response.json()
    assert body["active"] is True and body["child"]["id"] == child_id and body["child"]["name"] == "Mia Rose"
    assert parent.get("/api/auth/child-mode").json()["child"]["id"] == child_id
    assert parent.post("/api/auth/child-mode", json={"child_id": 9999}).status_code == 403


def test_child_mode_blocks_parent_routes(make: Any, codes: list, db_factory: Any) -> None:
    parent, child_id = family(make, codes, db_factory)
    sibling = add_child(db_factory, profile_id(parent), name="Leo")
    parent.post("/api/auth/child-mode", json={"child_id": child_id})
    blocked = [
        parent.get("/api/child/"),
        parent.get(f"/api/child/{sibling}"),
        parent.get("/api/child/family"),
        parent.post("/api/child/invitations", json={"email": "x@example.com"}),
        parent.patch(f"/api/child/{child_id}/details", json={"loves": ["x"]}),
        parent.delete(f"/api/child/{child_id}"),
        parent.get("/api/auth/user/me"),
        parent.post("/api/auth/logout"),
        parent.post("/api/auth/child-pin/change", json={"current_pin": "2468", "new_pin": "1111"}),
        parent.post("/api/game/submit", json={"child_id": sibling, "answers": []}),
        parent.get(f"/api/learning/children/{sibling}/schedule"),
    ]
    for response in blocked:
        assert response.status_code == 403 and response.json()["code"] == "child_mode"
    assert parent.get(f"/api/child/{child_id}").status_code == 200
    assert parent.get(f"/api/learning/children/{child_id}/schedule").status_code != 403
    assert parent.get(f"/api/game/attempts/{child_id}").status_code != 403
    submit = parent.post("/api/game/submit", json={"child_id": child_id, "answers": []})
    assert submit.status_code == 400 and submit.json()["detail"] == "No answers submitted"
    # The child id in the URL decides; the family PIN still guards the way out.
    assert parent.get("/api/auth/child-pin").json()["pin_set"] is True


def test_signup_and_login_are_not_child_mode(make: Any, codes: list, db_factory: Any) -> None:
    parent, child_id = family(make, codes, db_factory)
    parent.post("/api/auth/child-mode", json={"child_id": child_id})
    started = parent.post("/api/auth/email/start", json={"email": "new.person@example.com"})
    assert started.status_code == 202
    # Asking for a code does not unlock the parent app.
    assert parent.get("/api/auth/user/me").status_code == 403
    verified = parent.post(
        "/api/auth/email/verify",
        json={"email": "new.person@example.com", "code": codes[-1][1], "name": "New Person"},
    )
    assert verified.status_code == 200
    assert parent.get("/api/auth/child-mode").json()["active"] is False
    assert parent.get("/api/auth/user/me").status_code == 200


def test_exit_needs_the_pin(make: Any, codes: list, db_factory: Any) -> None:
    parent, child_id = family(make, codes, db_factory)
    assert parent.post("/api/auth/child-mode/exit", json={"pin": "2468"}).json()["code"] == "not_in_child_mode"
    parent.post("/api/auth/child-mode", json={"child_id": child_id})
    response = parent.post("/api/auth/child-mode/exit", json={"pin": "1111"})
    assert response.status_code == 400 and response.json()["code"] == "wrong_pin"
    assert parent.get("/api/child/").status_code == 403
    response = parent.post("/api/auth/child-mode/exit", json={"pin": "2468"})
    assert response.status_code == 200 and response.json()["active"] is False
    assert parent.get("/api/child/").status_code == 200
    assert parent.get("/api/auth/child-mode").json()["active"] is False


def test_verify_and_forgot_also_end_child_mode(make: Any, codes: list, db_factory: Any, pin_codes: list) -> None:
    parent, child_id = family(make, codes, db_factory)
    parent.post("/api/auth/child-mode", json={"child_id": child_id})
    response = parent.post("/api/auth/child-pin/verify", json={"pin": "2468", "child_id": 9999})
    assert response.status_code == 200 and response.json()["child_mode_ended"] is True
    parent.post("/api/auth/child-mode", json={"child_id": child_id})
    for _ in range(5):
        parent.post("/api/auth/child-mode/exit", json={"pin": "0000"})
    assert parent.post("/api/auth/child-mode/exit", json={"pin": "2468"}).json()["code"] == "pin_locked"
    assert parent.post("/api/auth/child-pin/forgot/start", json={}).status_code == 202
    response = parent.post("/api/auth/child-pin/forgot/reset", json={"code": pin_codes[-1][1], "new_pin": "8642"})
    assert response.status_code == 200 and response.json()["child_mode_ended"] is True
    assert parent.get("/api/child/").status_code == 200


def test_child_mode_needs_sign_in(make: Any) -> None:
    public = make()
    assert public.post("/api/auth/child-mode", json={"child_id": 1}).status_code in (401, 403)
    assert public.get("/api/auth/child-pin").status_code in (401, 403)
    assert public.post("/api/auth/child-pin/forgot/start", json={}).status_code in (401, 403)
