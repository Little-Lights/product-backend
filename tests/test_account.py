"""Phase 8, item 15: family data export and account deletion with a 30 day grace period."""
import json
from datetime import datetime, timedelta
from pathlib import Path
from collections.abc import Iterator
from typing import Any, Callable

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from tests.test_family import HELPER, OTHER, PARENT, STRANGER, add_child, join, profile_id, sign_in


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


def stored(media: Path, name: str) -> str:
    path = media / "media" / "images" / name
    path.write_bytes(b"file")
    return f"media/images/{name}"


def fill_family(db_factory: Any, media: Path, owner_profile: int, child_id: int, author_id: int) -> dict:
    """Notes, a routine with a step, a day item, a cheer and coins, with real files on disk."""
    from db.models import Cheer, CoinLedger, DayItem, Note, Routine, RoutineStep

    db = db_factory()
    routine: Any = Routine(child_id=child_id, name="Morning", created_by=author_id)
    routine.steps.append(RoutineStep(position=0, text="Wake up", photo_url=stored(media, "step.jpg")))
    db.add(routine)
    db.flush()
    db.add_all([
        Note(child_id=child_id, author_id=author_id, body="Said hello to Sam", photo_url=stored(media, "note.jpg")),
        DayItem(child_id=child_id, kind="ROUTINE", title="Morning", routine_id=routine.id, days=["MON"], time_local="07:30", timezone="Asia/Kolkata"),
        Cheer(child_id=child_id, from_user=author_id, text="Well done", media_url=stored(media, "cheer.m4a"), media_kind="audio"),
        CoinLedger(child_id=child_id, delta=3, kind="EARN_ROUTINE", ref_id="r-1", subject_id="x", created_by=author_id),
    ])
    db.commit()
    db.close()
    return {"step": "step.jpg", "note": "note.jpg", "cheer": "cheer.m4a"}


def set_due(db_factory: Any, email: str, delta: timedelta) -> None:
    from db.models import User

    db = db_factory()
    row: Any = db.query(User).filter(User.email == email).one()
    row.delete_requested_at = datetime.now() - timedelta(days=30)
    row.delete_after = datetime.now() + delta
    db.commit()
    db.close()


def counts(db_factory: Any) -> dict:
    from db.models import Base

    db = db_factory()
    try:
        return {table.name: db.query(table).count() for table in Base.metadata.sorted_tables}
    finally:
        db.close()


def orphans(db_factory: Any) -> list:
    """Every foreign key that points at a row that is gone."""
    from sqlalchemy import select

    from db.models import Base

    db = db_factory()
    bad = []
    for table in Base.metadata.sorted_tables:
        for fk in table.foreign_keys:
            ref = fk.column
            missing = db.execute(
                select(fk.parent).where(fk.parent.isnot(None), fk.parent.notin_(select(ref)))
            ).all()
            if missing:
                bad.append((table.name, fk.parent.name, len(missing)))
    db.close()
    return bad


def enter_child_mode(client: TestClient, child_id: int) -> None:
    client.post("/api/auth/child-pin", json={"pin": "2468"})
    assert client.post("/api/auth/child-mode", json={"child_id": child_id}).status_code == 200


def ask_delete(client: TestClient, email: str = PARENT, **extra: Any) -> Any:
    return client.post("/api/account/deletion", json={"confirm_email": email, **extra})


# ---------- export ----------

def test_owner_exports_everything_but_no_secrets(make: Any, codes: list, db_factory: Any, media: Path) -> None:
    parent = sign_in(make, codes, PARENT)
    pid = profile_id(parent)
    child_id = add_child(db_factory, pid)
    from db.models import User

    db = db_factory()
    owner_id = db.query(User).filter(User.email == PARENT).one().id
    db.close()
    fill_family(db_factory, media, pid, child_id, owner_id)
    sent = parent.post("/api/child/invitations", json={"email": HELPER, "role": "GUARDIAN"}).json()
    parent.post("/api/auth/child-pin", json={"pin": "2468"})

    response = parent.get("/api/account/export")
    assert response.status_code == 200, response.text
    assert response.headers["content-disposition"].startswith('attachment; filename="little-lights-export-')
    body = response.json()
    assert body["version"] == 1 and body["account"]["email"] == PARENT and body["family"]["child_mode_pin_set"] is True
    kid = body["children"][0]
    assert kid["name"] == "Mia Rose" and kid["notes"][0]["body"] == "Said hello to Sam"
    assert kid["routines"][0]["steps"][0]["text"] == "Wake up"
    assert kid["day_items"][0]["title"] == "Morning" and kid["cheers"][0]["text"] == "Well done"
    assert kid["coin_ledger"][0]["delta"] == 3
    assert body["members"][0]["email"] == HELPER
    text = response.text
    assert sent["id"] and "pin_hash" not in text and '"password"' not in text and "2468" not in text
    db = db_factory()
    from db.models import Invitation

    code = db.query(Invitation).one().code
    db.close()
    assert f'"{code}"' not in text and '"code"' not in text


def test_export_who_may_download(make: Any, codes: list, db_factory: Any) -> None:
    parent = sign_in(make, codes, PARENT)
    pid = profile_id(parent)
    add_child(db_factory, pid)
    co_parent, _ = join(make, codes, db_factory, parent, HELPER, role="PARENT")
    guardian, _ = join(make, codes, db_factory, parent, OTHER, role="GUARDIAN")
    stranger = sign_in(make, codes, STRANGER)

    assert co_parent.get(f"/api/account/export?profile_id={pid}").status_code == 200
    refused = guardian.get(f"/api/account/export?profile_id={pid}")
    assert refused.status_code == 403 and refused.json()["code"] == "not_allowed"
    assert stranger.get(f"/api/account/export?profile_id={pid}").status_code == 404
    assert stranger.get("/api/account/export?profile_id=9999").status_code == 404
    assert make().get("/api/account/export").status_code == 401
    # a stranger's own export has only their own (empty) family
    assert stranger.get("/api/account/export").json()["children"] == []


def test_export_is_blocked_in_child_mode_and_rate_limited(make: Any, codes: list, db_factory: Any) -> None:
    parent = sign_in(make, codes, PARENT)
    add_child(db_factory, profile_id(parent))
    for _ in range(5):
        assert parent.get("/api/account/export").status_code == 200
    assert parent.get("/api/account/export").status_code == 429
    other = sign_in(make, codes, HELPER)
    enter_child_mode(other, add_child(db_factory, profile_id(other)))
    blocked = other.get("/api/account/export")
    assert blocked.status_code == 403 and blocked.json()["code"] == "child_mode"


# ---------- asking, checking, cancelling ----------

def test_request_status_and_cancel(make: Any, codes: list, outbox: Any) -> None:
    parent = sign_in(make, codes, PARENT)
    assert parent.get("/api/account/deletion").json()["pending"] is False
    assert ask_delete(parent, "wrong@example.com").json()["code"] == "email_mismatch"
    assert parent.post("/api/account/deletion", json={}).status_code == 422

    before = len(outbox.full)
    response = ask_delete(parent, PARENT.upper())
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["pending"] is True and body["grace_days"] == 30 and body["days_left"] == 30
    asked = datetime.fromisoformat(body["requested_at"])
    assert datetime.fromisoformat(body["delete_after"]) - asked == timedelta(days=30)
    mail = outbox.full[before]
    assert mail["to"] == PARENT and "30 days" in mail["text"] and body["delete_after"][:10] in mail["text"]
    assert len(outbox.full) == before + 1

    again = ask_delete(parent)  # asking twice keeps the first date and sends nothing new
    assert again.status_code == 200 and again.json()["delete_after"] == body["delete_after"]
    assert len(outbox.full) == before + 1
    assert parent.get("/api/child/family").status_code == 200  # signing in and using the app still works

    assert parent.delete("/api/account/deletion").json()["pending"] is False
    assert parent.get("/api/account/deletion").json()["pending"] is False
    assert parent.delete("/api/account/deletion").json()["code"] == "no_deletion_pending"


def test_cancel_after_the_30_days_is_refused(make: Any, codes: list, db_factory: Any) -> None:
    parent = sign_in(make, codes, PARENT)
    ask_delete(parent)
    set_due(db_factory, PARENT, -timedelta(hours=1))
    gone = parent.delete("/api/account/deletion")
    assert gone.status_code == 410 and gone.json()["code"] == "grace_over"
    assert parent.get("/api/account/deletion").json()["days_left"] == 0


def test_owner_with_other_members_must_acknowledge(make: Any, codes: list, db_factory: Any) -> None:
    parent = sign_in(make, codes, PARENT)
    add_child(db_factory, profile_id(parent))
    join(make, codes, db_factory, parent, HELPER, role="PARENT")
    parent.post("/api/child/invitations", json={"email": OTHER})  # still waiting, so not a member
    assert parent.get("/api/account/deletion").json()["will_remove"] == {
        "children": 1, "other_members": [{"email": HELPER, "role": "PARENT", "label": None}],
    }
    refused = ask_delete(parent)
    assert refused.status_code == 409 and refused.json()["code"] == "family_has_members"
    assert refused.json()["other_members"][0]["email"] == HELPER and refused.json()["children"] == 1
    assert parent.get("/api/account/deletion").json()["pending"] is False
    assert ask_delete(parent, acknowledge_family_removal=True).status_code == 201


def test_a_member_can_leave_without_acknowledging(make: Any, codes: list, db_factory: Any) -> None:
    parent = sign_in(make, codes, PARENT)
    add_child(db_factory, profile_id(parent))
    helper, _ = join(make, codes, db_factory, parent, HELPER, role="GUARDIAN")
    assert helper.get("/api/account/deletion").json()["will_remove"]["other_members"] == []
    assert ask_delete(helper, HELPER).status_code == 201


def test_child_mode_cannot_use_account_routes(make: Any, codes: list, db_factory: Any) -> None:
    parent = sign_in(make, codes, PARENT)
    child_id = add_child(db_factory, profile_id(parent))
    enter_child_mode(parent, child_id)
    for call in (
        lambda: parent.get("/api/account/deletion"),
        lambda: ask_delete(parent),
        lambda: parent.delete("/api/account/deletion"),
        lambda: parent.get("/api/account/export"),
    ):
        response = call()
        assert response.status_code == 403 and response.json()["code"] == "child_mode"


def test_account_routes_need_sign_in(make: Any) -> None:
    client = make()
    assert client.get("/api/account/deletion").status_code == 401
    assert client.post("/api/account/deletion", json={"confirm_email": PARENT}).status_code == 401
    assert client.delete("/api/account/deletion").status_code == 401


# ---------- the permanent delete ----------

def test_purge_only_takes_accounts_past_30_days(make: Any, codes: list, db_factory: Any) -> None:
    from db.models import User
    from utils.account_data import purge_due

    parent = sign_in(make, codes, PARENT)
    helper = sign_in(make, codes, HELPER)
    sign_in(make, codes, OTHER)
    ask_delete(parent)
    ask_delete(helper, HELPER)
    set_due(db_factory, PARENT, -timedelta(minutes=1))
    set_due(db_factory, HELPER, timedelta(days=2))
    db = db_factory()
    assert purge_due(db) == {"due": 1, "deleted": 1, "failed": 0, "files_removed": 0}
    left = sorted(user.email for user in db.query(User).all())
    db.close()
    assert left == [HELPER, OTHER]
    db = db_factory()
    assert purge_due(db)["due"] == 0  # safe to run again
    db.close()


def test_owner_purge_removes_the_family_files_and_everything_else(make: Any, codes: list, db_factory: Any, media: Path) -> None:
    from db.models import Skill, User
    from utils.account_data import purge_due

    parent = sign_in(make, codes, PARENT)
    pid = profile_id(parent)
    child_id = add_child(db_factory, pid)
    db = db_factory()
    owner_id = db.query(User).filter(User.email == PARENT).one().id
    db.close()
    files = fill_family(db_factory, media, pid, child_id, owner_id)
    avatar = stored(media, "me.jpg")
    kid_photo = stored(media, "kid.jpg")
    from db.models import Child, Profile

    db = db_factory()
    db.query(Profile).filter(Profile.id == pid).update({"avatar_url": avatar})
    db.query(Child).filter(Child.id == child_id).update({"avatar_url": kid_photo})
    db.commit()
    skills_before = db.query(Skill).count()
    db.close()
    helper, _ = join(make, codes, db_factory, parent, HELPER, role="PARENT")
    outsider = sign_in(make, codes, STRANGER)
    outsider_child = add_child(db_factory, profile_id(outsider), name="Zed")
    ask_delete(parent, acknowledge_family_removal=True)
    set_due(db_factory, PARENT, -timedelta(minutes=1))
    parent_files = [*files.values(), "me.jpg", "kid.jpg"]
    assert all((media / "media" / "images" / name).exists() for name in parent_files)

    db = db_factory()
    summary = purge_due(db)
    db.close()
    assert summary == {"due": 1, "deleted": 1, "failed": 0, "files_removed": 5}
    assert not any((media / "media" / "images" / name).exists() for name in parent_files)
    assert orphans(db_factory) == []
    db = db_factory()
    assert db.query(Child).filter(Child.id == child_id).count() == 0
    assert db.query(Child).filter(Child.id == outsider_child).count() == 1
    assert db.query(User).filter(User.email == PARENT).count() == 0
    assert db.query(User).filter(User.email == STRANGER).count() == 1
    assert db.query(Skill).count() == skills_before  # shared skills stay
    db.close()
    # the co-parent's own account is untouched, but the family they were in is gone
    assert helper.get("/api/child/family").status_code == 200
    assert counts(db_factory)["children"] == 1
    from db.models import Invitation

    db = db_factory()
    assert db.query(Invitation).filter(Invitation.email == PARENT).count() == 0
    db.close()


def test_member_purge_keeps_the_family(make: Any, codes: list, db_factory: Any, media: Path) -> None:
    from db.models import Cheer, Invitation, Note, Profile, User
    from utils.account_data import purge_due

    parent = sign_in(make, codes, PARENT)
    pid = profile_id(parent)
    child_id = add_child(db_factory, pid)
    helper, _ = join(make, codes, db_factory, parent, HELPER, role="GUARDIAN")
    db = db_factory()
    helper_user: Any = db.query(User).filter(User.email == HELPER).one()
    helper_id = helper_user.id
    helper_profile: Any = db.query(Profile).filter(Profile.user_id == helper_id).one()
    helper_profile.avatar_url = stored(media, "helper.jpg")
    db.add(Note(child_id=child_id, author_id=helper_id, body="From the guardian"))
    db.add(Cheer(child_id=child_id, from_user=helper_id, text="Go Mia"))
    db.commit()
    db.close()
    ask_delete(helper, HELPER)
    set_due(db_factory, HELPER, -timedelta(minutes=1))
    db = db_factory()
    assert purge_due(db)["deleted"] == 1
    db.close()

    assert not (media / "media" / "images" / "helper.jpg").exists()
    assert orphans(db_factory) == []
    db = db_factory()
    assert db.query(User).filter(User.email == HELPER).count() == 0
    assert db.query(Invitation).filter(Invitation.email == HELPER).count() == 0
    note: Any = db.query(Note).one()
    assert note.body == "From the guardian" and note.author_id is None
    assert db.query(Cheer).one().from_user is None
    db.close()
    assert [m["email"] for m in parent.get("/api/child/family").json()["members"] if m.get("email")] == [PARENT]
    assert parent.get("/api/account/export").json()["children"][0]["notes"][0]["author_id"] is None


def test_default_avatar_file_is_never_deleted(make: Any, codes: list, db_factory: Any, media: Path) -> None:
    from utils.account_data import purge_due

    default = media / "media" / "images" / "default.jpeg"
    default.write_bytes(b"default")
    parent = sign_in(make, codes, PARENT)
    add_child(db_factory, profile_id(parent))
    ask_delete(parent)
    set_due(db_factory, PARENT, -timedelta(minutes=1))
    db = db_factory()
    assert purge_due(db)["files_removed"] == 0
    db.close()
    assert default.exists()


def test_a_missing_file_does_not_stop_the_delete(make: Any, codes: list, db_factory: Any, media: Path) -> None:
    from db.models import Profile, User
    from utils.account_data import purge_due

    parent = sign_in(make, codes, PARENT)
    db = db_factory()
    db.query(Profile).update({"avatar_url": "media/images/never-existed.jpg"})
    db.commit()
    db.close()
    ask_delete(parent)
    set_due(db_factory, PARENT, -timedelta(minutes=1))
    db = db_factory()
    assert purge_due(db)["deleted"] == 1
    assert db.query(User).count() == 0
    db.close()


def test_deleted_person_can_sign_up_again_fresh(make: Any, codes: list, db_factory: Any) -> None:
    from utils.account_data import purge_due

    parent = sign_in(make, codes, PARENT)
    add_child(db_factory, profile_id(parent))
    ask_delete(parent)
    set_due(db_factory, PARENT, -timedelta(minutes=1))
    db = db_factory()
    purge_due(db)
    db.close()
    again = sign_in(make, codes, PARENT)
    assert again.get("/api/child/family").json()["children"] == []


# ---------- the scheduler route ----------

def test_job_route_token_rules(make: Any, codes: list, db_factory: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    parent = sign_in(make, codes, PARENT)
    ask_delete(parent)
    set_due(db_factory, PARENT, -timedelta(minutes=1))
    client = make()
    token = "t" * 40
    monkeypatch.delenv("ACCOUNT_JOB_TOKEN", raising=False)
    assert client.post("/api/account/deletion/run", headers={"X-Job-Token": token}).json()["code"] == "job_disabled"
    monkeypatch.setenv("ACCOUNT_JOB_TOKEN", "short")
    assert client.post("/api/account/deletion/run", headers={"X-Job-Token": "short"}).status_code == 503
    monkeypatch.setenv("ACCOUNT_JOB_TOKEN", token)
    assert client.post("/api/account/deletion/run").status_code == 403
    wrong = client.post("/api/account/deletion/run", headers={"X-Job-Token": "x" * 40})
    assert wrong.status_code == 403 and wrong.json()["code"] == "bad_job_token"
    assert counts(db_factory)["users"] == 1
    ok = client.post("/api/account/deletion/run", headers={"X-Job-Token": token})
    assert ok.status_code == 200 and ok.json() == {"due": 1, "deleted": 1, "failed": 0, "files_removed": 0}
    assert counts(db_factory)["users"] == 0
    assert client.post("/api/account/deletion/run", headers={"X-Job-Token": token}).json()["due"] == 0


def test_one_failure_does_not_stop_the_others(make: Any, codes: list, db_factory: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    import utils.account_data as account_data

    parent = sign_in(make, codes, PARENT)
    helper = sign_in(make, codes, HELPER)
    ask_delete(parent)
    ask_delete(helper, HELPER)
    set_due(db_factory, PARENT, -timedelta(minutes=1))
    set_due(db_factory, HELPER, -timedelta(minutes=1))
    real = account_data.delete_account_now

    def flaky(db: Any, user: Any) -> dict:
        if user.email == PARENT:
            raise RuntimeError("boom")
        return real(db, user)

    monkeypatch.setattr(account_data, "delete_account_now", flaky)
    db = db_factory()
    summary = account_data.purge_due(db)
    db.close()
    assert summary["due"] == 2 and summary["deleted"] == 1 and summary["failed"] == 1
    assert counts(db_factory)["users"] == 1


def test_script_is_importable_and_prints_a_summary(make: Any, codes: list, db_factory: Any, monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    import importlib

    script = importlib.import_module("scripts.delete_accounts")
    assert callable(getattr(script, "main", None))
    parent = sign_in(make, codes, PARENT)
    ask_delete(parent)
    set_due(db_factory, PARENT, -timedelta(minutes=1))
    monkeypatch.setattr(script, "SessionLocal", db_factory, raising=False)
    code = script.main()
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert code in (0, None) and out["deleted"] == 1
