"""Phase 3: family members, invites, join requests and photos.

Every email is caught by the outbox fixture in conftest.py; nothing is sent.
Photos are saved under a temp folder (R2 is off in tests).
"""
import io
from collections.abc import Iterator
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

PARENT = "parent.a@example.com"
HELPER = "helper.b@example.com"
OTHER = "other.c@example.com"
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
def media(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "media" / "images").mkdir(parents=True)
    return tmp_path


def _code_for(codes: list, email: str) -> str:
    return [code for to, code in codes if to == email][-1]


def verify(make: Any, codes: list, email: str, **extra: Any) -> tuple:
    client = make()
    assert client.post("/api/auth/email/start", json={"email": email}).status_code < 300
    response = client.post(
        "/api/auth/email/verify",
        json={"email": email, "code": _code_for(codes, email), "name": email.split(".")[0].title(), **extra},
    )
    return client, response


def sign_in(make: Any, codes: list, email: str, **extra: Any) -> TestClient:
    client, response = verify(make, codes, email, **extra)
    assert response.status_code == 200, response.text
    return client


def profile_id(client: TestClient) -> int:
    return client.get("/api/child/family").json()["profile_id"]


def add_child(db_factory: Any, owner_profile_id: int, name: str = "Mia Rose") -> int:
    from db.models import Child

    db = db_factory()
    child: Any = Child(profile_id=owner_profile_id, name=name)
    db.add(child)
    db.commit()
    child_id = child.id
    db.close()
    return child_id


def change_invite(db_factory: Any, invite_id: int, **fields: Any) -> None:
    from db.models import Invitation

    db = db_factory()
    db.query(Invitation).filter(Invitation.id == invite_id).update(fields)
    db.commit()
    db.close()


def invite(client: TestClient, email: str, **extra: Any) -> dict:
    response = client.post("/api/child/invitations", json={"email": email, **extra})
    assert response.status_code == 201, response.text
    return response.json()


def code_of(db_factory: Any, invite_id: int) -> str:
    from db.models import Invitation

    db = db_factory()
    code = db.query(Invitation).filter(Invitation.id == invite_id).one().code
    db.close()
    return code


def join(make: Any, codes: list, db_factory: Any, parent: TestClient, email: str, role: str = "PARENT") -> tuple:
    sent = invite(parent, email, role=role)
    member = sign_in(make, codes, email, invitation_code=code_of(db_factory, sent["id"]))
    return member, sent


def jpeg_bytes(size: tuple = (200, 100), with_gps: bool = False) -> bytes:
    img = Image.new("RGB", size, (200, 120, 40))
    out = io.BytesIO()
    if with_gps:
        exif = Image.Exif()
        exif[0x010F] = "TestCam"
        gps = exif.get_ifd(0x8825)
        gps[1] = "N"
        gps[2] = (12.0, 58.0, 0.0)
        img.save(out, format="JPEG", exif=exif)
    else:
        img.save(out, format="JPEG")
    return out.getvalue()


# ---------- invites ----------

def test_invite_has_24_hours_and_old_fields(make: Any, codes: list, outbox: list) -> None:
    parent = sign_in(make, codes, PARENT)
    body = invite(parent, HELPER)
    for key in ("id", "profile_id", "child_id", "email", "role", "is_accepted", "created_at", "detail"):
        assert key in body
    assert body["state"] == "pending"
    expires = datetime.fromisoformat(body["expires_at"])
    assert timedelta(hours=23, minutes=59) < expires - datetime.now() <= timedelta(hours=24)
    assert outbox[-1][0] == HELPER


def test_join_by_sign_in_code_and_list_family(make: Any, codes: list, db_factory: Any) -> None:
    parent = sign_in(make, codes, PARENT)
    helper, sent = join(make, codes, db_factory, parent, HELPER, role="PARENT")
    family = parent.get("/api/child/family").json()
    assert family["my_role"] == "owner" and family["can_manage"] is True
    assert [m["email"] for m in family["members"]] == [PARENT, HELPER]
    assert family["members"][1]["role"] == "PARENT" and family["members"][1]["joined_at"]
    assert family["pending_invites"] == []
    mine = helper.get("/api/child/family", params={"profile_id": family["profile_id"]}).json()
    assert mine["my_role"] == "PARENT" and mine["can_manage"] is True


def test_existing_user_accepts_through_sign_in(make: Any, codes: list, db_factory: Any) -> None:
    parent = sign_in(make, codes, PARENT)
    sign_in(make, codes, HELPER)
    sent = invite(parent, HELPER, role="CARER")
    helper = sign_in(make, codes, HELPER, invitation_code=code_of(db_factory, sent["id"]))
    family = helper.get("/api/child/family", params={"profile_id": profile_id(parent)}).json()
    assert family["my_role"] == "CARER" and family["can_manage"] is False
    assert "pending_invites" not in family


@pytest.mark.parametrize(
    "change, status, code",
    [
        ({"expires_at": datetime.now() - timedelta(minutes=1)}, 410, "invite_expired"),
        ({"revoked_at": datetime.now()}, 410, "invite_cancelled"),
        ({"is_accepted": True}, 409, "invite_used"),
    ],
)
def test_sign_in_with_bad_invite(make: Any, codes: list, db_factory: Any, change: dict, status: int, code: str) -> None:
    parent = sign_in(make, codes, PARENT)
    sent = invite(parent, HELPER)
    change_invite(db_factory, sent["id"], **change)
    _, response = verify(make, codes, HELPER, invitation_code=code_of(db_factory, sent["id"]))
    assert response.status_code == status and response.json()["code"] == code


def test_sign_in_with_wrong_email_or_unknown_code(make: Any, codes: list, db_factory: Any) -> None:
    parent = sign_in(make, codes, PARENT)
    sent = invite(parent, HELPER)
    _, response = verify(make, codes, OTHER, invitation_code=code_of(db_factory, sent["id"]))
    assert response.status_code == 400 and response.json()["code"] == "invitation_email_mismatch"
    _, response = verify(make, codes, STRANGER, invitation_code="000000x")
    assert response.status_code == 404 and response.json()["code"] == "invitation_not_found"


def test_old_accept_route(make: Any, codes: list, db_factory: Any) -> None:
    parent = sign_in(make, codes, PARENT)
    helper = sign_in(make, codes, HELPER)
    first = invite(parent, HELPER)
    response = helper.post("/api/child/invitations/accept", json={"code": code_of(db_factory, first["id"])})
    assert response.status_code == 200 and response.json()["is_accepted"] is True

    second = invite(parent, HELPER, child_id=add_child(db_factory, profile_id(parent)))
    change_invite(db_factory, second["id"], expires_at=datetime.now() - timedelta(seconds=1))
    response = helper.post("/api/child/invitations/accept", json={"code": code_of(db_factory, second["id"])})
    assert response.status_code == 410 and response.json()["code"] == "invite_expired"
    change_invite(db_factory, second["id"], expires_at=None, revoked_at=datetime.now())
    response = helper.post("/api/child/invitations/accept", json={"code": code_of(db_factory, second["id"])})
    assert response.status_code == 410 and response.json()["code"] == "invite_cancelled"


def test_preview(make: Any, codes: list, db_factory: Any) -> None:
    parent = sign_in(make, codes, PARENT)
    child_id = add_child(db_factory, profile_id(parent))
    sent = invite(parent, HELPER, child_id=child_id, role="FAMILY", label="Grandma")
    public = make()
    body = public.get("/api/child/invitations/preview", params={"code": code_of(db_factory, sent["id"])}).json()
    assert body["state"] == "pending" and body["child_name"] == "Mia"
    assert body["inviter_name"] and body["role"] == "FAMILY" and body["label"] == "Grandma"
    assert body["email_hint"] == "h***@example.com"
    change_invite(db_factory, sent["id"], expires_at=datetime.now() - timedelta(seconds=1))
    body = public.get("/api/child/invitations/preview", params={"code": code_of(db_factory, sent["id"])}).json()
    assert body["state"] == "expired"
    response = public.get("/api/child/invitations/preview", params={"code": "nope"})
    assert response.status_code == 404 and response.json()["code"] == "invite_not_found"


def test_preview_is_rate_limited(make: Any) -> None:
    public = make()
    for _ in range(30):
        assert public.get("/api/child/invitations/preview", params={"code": "123456"}).status_code == 404
    assert public.get("/api/child/invitations/preview", params={"code": "123456"}).status_code == 429


def test_resend(make: Any, codes: list, db_factory: Any, outbox: list) -> None:
    parent = sign_in(make, codes, PARENT)
    sent = invite(parent, HELPER)
    old_code = code_of(db_factory, sent["id"])
    change_invite(db_factory, sent["id"], expires_at=datetime.now() - timedelta(hours=1))
    before = len(outbox)
    response = parent.post(f"/api/child/invitations/{sent['id']}/resend")
    assert response.status_code == 200 and response.json()["state"] == "pending"
    assert len(outbox) == before + 1
    new_code = code_of(db_factory, sent["id"])
    assert new_code != old_code
    assert make().get("/api/child/invitations/preview", params={"code": old_code}).status_code == 404
    other = sign_in(make, codes, OTHER)
    assert other.post(f"/api/child/invitations/{sent['id']}/resend").status_code == 404
    sign_in(make, codes, HELPER, invitation_code=new_code)
    response = parent.post(f"/api/child/invitations/{sent['id']}/resend")
    assert response.status_code == 409 and response.json()["code"] == "invite_used"


def test_cancel(make: Any, codes: list, db_factory: Any) -> None:
    parent = sign_in(make, codes, PARENT)
    sent = invite(parent, HELPER)
    other = sign_in(make, codes, OTHER)
    assert other.post(f"/api/child/invitations/{sent['id']}/cancel").status_code == 404
    response = parent.post(f"/api/child/invitations/{sent['id']}/cancel")
    assert response.status_code == 200 and response.json()["state"] == "cancelled"
    assert parent.post(f"/api/child/invitations/{sent['id']}/cancel").status_code == 200
    code = code_of(db_factory, sent["id"])
    assert make().get("/api/child/invitations/preview", params={"code": code}).json()["state"] == "cancelled"
    _, response = verify(make, codes, HELPER, invitation_code=code)
    assert response.json()["code"] == "invite_cancelled"
    accepted = invite(parent, OTHER)
    other.post("/api/child/invitations/accept", json={"code": code_of(db_factory, accepted["id"])})
    assert parent.post(f"/api/child/invitations/{accepted['id']}/cancel").status_code == 409


def test_old_delete_invitation_still_works(make: Any, codes: list) -> None:
    parent = sign_in(make, codes, PARENT)
    sent = invite(parent, HELPER)
    response = parent.delete(f"/api/child/invitations/{sent['id']}")
    assert response.status_code == 200 and response.json() == {"detail": "Invitation revoked"}


# ---------- members ----------

def test_change_role_and_label(make: Any, codes: list, db_factory: Any) -> None:
    parent = sign_in(make, codes, PARENT)
    child_id = add_child(db_factory, profile_id(parent))
    helper, sent = join(make, codes, db_factory, parent, HELPER, role="GUARDIAN")
    response = parent.patch(f"/api/child/family/members/{sent['id']}", json={"role": "CARER", "label": "Nanny"})
    assert response.status_code == 200
    assert response.json()["role"] == "CARER" and response.json()["label"] == "Nanny"
    assert response.json()["access"] == "guardian"
    assert helper.get(f"/api/child/{child_id}").json()["access"] == "guardian"
    assert helper.patch(f"/api/child/family/members/{sent['id']}", json={"role": "PARENT"}).status_code == 404
    response = parent.patch(f"/api/child/family/members/{sent['id']}", json={})
    assert response.status_code == 400 and response.json()["code"] == "nothing_to_change"


def test_invited_parent_can_manage(make: Any, codes: list, db_factory: Any) -> None:
    parent = sign_in(make, codes, PARENT)
    helper, _ = join(make, codes, db_factory, parent, HELPER, role="PARENT")
    _, sent = join(make, codes, db_factory, parent, OTHER, role="GUARDIAN")
    response = helper.patch(f"/api/child/family/members/{sent['id']}", json={"role": "THERAPIST"})
    assert response.status_code == 200 and response.json()["access"] == "external"


def test_remove_member(make: Any, codes: list, db_factory: Any) -> None:
    parent = sign_in(make, codes, PARENT)
    child_id = add_child(db_factory, profile_id(parent))
    helper, sent = join(make, codes, db_factory, parent, HELPER, role="GUARDIAN")
    other, other_sent = join(make, codes, db_factory, parent, OTHER, role="GUARDIAN")
    assert other.delete(f"/api/child/family/members/{sent['id']}").status_code == 404
    response = parent.delete(f"/api/child/family/members/{sent['id']}")
    assert response.status_code == 200
    assert helper.get("/api/child/family", params={"profile_id": profile_id(parent)}).status_code == 404
    assert helper.get(f"/api/child/{child_id}").status_code == 404
    emails = [m["email"] for m in parent.get("/api/child/family").json()["members"]]
    assert emails == [PARENT, OTHER]


def test_leave_family(make: Any, codes: list, db_factory: Any) -> None:
    parent = sign_in(make, codes, PARENT)
    family_id = profile_id(parent)
    helper, _ = join(make, codes, db_factory, parent, HELPER, role="FAMILY")
    response = parent.post("/api/child/family/leave", json={"profile_id": family_id})
    assert response.status_code == 400 and response.json()["code"] == "owner_cannot_leave"
    assert helper.post("/api/child/family/leave", json={"profile_id": family_id}).status_code == 200
    assert helper.get("/api/child/family", params={"profile_id": family_id}).status_code == 404
    assert helper.post("/api/child/family/leave", json={"profile_id": family_id}).status_code == 404


def test_cross_family_is_refused(make: Any, codes: list, db_factory: Any, media: Path) -> None:
    parent = sign_in(make, codes, PARENT)
    family_id = profile_id(parent)
    child_id = add_child(db_factory, family_id)
    _, sent = join(make, codes, db_factory, parent, HELPER, role="GUARDIAN")
    pending = invite(parent, OTHER)
    stranger = sign_in(make, codes, STRANGER)
    assert stranger.get("/api/child/family", params={"profile_id": family_id}).status_code == 404
    assert stranger.patch(f"/api/child/family/members/{sent['id']}", json={"role": "PARENT"}).status_code == 404
    assert stranger.delete(f"/api/child/family/members/{sent['id']}").status_code == 404
    assert stranger.post("/api/child/family/leave", json={"profile_id": family_id}).status_code == 404
    assert stranger.post(f"/api/child/invitations/{pending['id']}/resend").status_code == 404
    assert stranger.post(f"/api/child/invitations/{pending['id']}/cancel").status_code == 404
    files = {"avatar_file": ("a.jpg", jpeg_bytes(), "image/jpeg")}
    assert stranger.post(f"/api/child/{child_id}/avatar", files=files).status_code == 404
    assert stranger.delete(f"/api/child/{child_id}/avatar").status_code == 404
    assert stranger.put(f"/api/child/{child_id}/avatar/art", json={"art_id": "ben"}).status_code == 404


def test_family_routes_need_sign_in(make: Any) -> None:
    public = make()
    assert public.get("/api/child/family").status_code in (401, 403)
    assert public.get("/api/child/invite-requests").status_code in (401, 403)
    assert public.post("/api/child/family/leave", json={"profile_id": 1}).status_code in (401, 403)
    assert public.put("/api/auth/profile/avatar/art", json={"art_id": "ben"}).status_code in (401, 403)
    assert public.delete("/api/auth/profile/avatar").status_code in (401, 403)


# ---------- join requests ----------

def _ask(client: TestClient, name: str = "Auntie Jo", requester: str = HELPER, parent: str = PARENT) -> Any:
    return client.post(
        "/api/child/invitations/request",
        json={"requester_name": name, "requester_email": requester, "parent_email": parent},
    )


def test_join_request_approve(make: Any, codes: list, db_factory: Any, outbox: list) -> None:
    parent = sign_in(make, codes, PARENT)
    before = len(outbox)
    response = _ask(make())
    assert response.status_code == 202
    assert outbox[before][0] == PARENT
    assert _ask(make()).status_code == 202
    requests = parent.get("/api/child/invite-requests").json()["requests"]
    assert len(requests) == 1 and requests[0]["requester_name"] == "Auntie Jo"
    other = sign_in(make, codes, OTHER)
    assert other.post(f"/api/child/invite-requests/{requests[0]['id']}/approve", json={}).status_code == 404
    response = parent.post(f"/api/child/invite-requests/{requests[0]['id']}/approve", json={"role": "FAMILY"})
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["request"]["outcome"] == "approved" and body["invitation"]["role"] == "FAMILY"
    assert body["invitation"]["label"] == "Auntie Jo" and body["invitation"]["state"] == "pending"
    assert outbox[-1][0] == HELPER
    again = parent.post(f"/api/child/invite-requests/{requests[0]['id']}/approve", json={})
    assert again.status_code == 409 and again.json()["code"] == "request_handled"
    assert parent.get("/api/child/invite-requests").json()["requests"] == []
    sign_in(make, codes, HELPER, invitation_code=code_of(db_factory, body["invitation"]["id"]))


def test_join_request_decline_and_pending_invite(make: Any, codes: list) -> None:
    parent = sign_in(make, codes, PARENT)
    _ask(make())
    _ask(make(), name="Sam", requester=OTHER)
    by_email = {r["requester_email"]: r["id"] for r in parent.get("/api/child/invite-requests").json()["requests"]}
    response = parent.post(f"/api/child/invite-requests/{by_email[HELPER]}/decline")
    assert response.status_code == 200 and response.json()["outcome"] == "declined"
    assert parent.post(f"/api/child/invite-requests/{by_email[HELPER]}/decline").status_code == 409
    invite(parent, OTHER)
    response = parent.post(f"/api/child/invite-requests/{by_email[OTHER]}/approve", json={})
    assert response.status_code == 409 and response.json()["code"] == "invite_pending"
    response = parent.post(f"/api/child/invite-requests/{by_email[OTHER]}/approve", json={"child_id": 999})
    assert response.status_code in (404, 409)


def test_join_request_unknown_parent_and_limits(make: Any, outbox: list) -> None:
    public = make()
    before = len(outbox)
    assert _ask(public, parent="nobody@example.com").status_code == 202
    assert len(outbox) == before
    response = _ask(public, requester=PARENT, parent=PARENT)
    assert response.status_code == 400 and response.json()["code"] == "same_email"
    statuses = [_ask(public, requester=f"r{i}@example.com", parent=f"p{i}@example.com").status_code for i in range(4)]
    assert statuses[:3] == [202, 202, 202] and statuses[3] == 429


# ---------- photos ----------

def _stored_file(media: Path, avatar_url: str) -> Path:
    return media / avatar_url


def test_grown_up_photo_upload_remove_and_art(make: Any, codes: list, media: Path) -> None:
    parent = sign_in(make, codes, PARENT)
    files = {"avatar_file": ("me.jpg", jpeg_bytes((3000, 1500), with_gps=True), "image/jpeg")}
    response = parent.post("/api/auth/profile/avatar", files=files)
    assert response.status_code == 200, response.text
    path = _stored_file(media, response.json()["avatar_url"])
    with Image.open(path) as saved:
        assert saved.format == "JPEG" and saved.size == (1024, 1024)
        assert len(saved.getexif()) == 0
    owner = parent.get("/api/child/family").json()["members"][0]
    assert owner["avatar_url"] == response.json()["avatar_url"]

    response = parent.put("/api/auth/profile/avatar/art", json={"art_id": "ben"})
    assert response.json() == {"avatar_url": "media/images/default.jpeg", "avatar_art_id": "ben"}
    assert not path.exists()
    response = parent.put("/api/auth/profile/avatar/art", json={"art_id": "not-a-picture"})
    assert response.status_code == 400 and response.json()["code"] == "unknown_art_id"

    png = io.BytesIO()
    Image.new("RGBA", (50, 80), (0, 0, 0, 0)).save(png, format="PNG")
    response = parent.post("/api/auth/profile/avatar", files={"avatar_file": ("a.png", png.getvalue(), "image/png")})
    assert response.status_code == 200 and response.json()["avatar_art_id"] is None
    path = _stored_file(media, response.json()["avatar_url"])
    response = parent.delete("/api/auth/profile/avatar")
    assert response.json() == {"avatar_url": "media/images/default.jpeg", "avatar_art_id": None}
    assert not path.exists()


@pytest.mark.parametrize(
    "data, status, code",
    [
        (b"", 400, "photo_empty"),
        (b"\xff\xd8\xff" + b"0" * (8 * 1024 * 1024), 413, "photo_too_large"),
        (b"hello, this is text", 415, "photo_type_not_allowed"),
        (b"\x00\x00\x00\x18ftypheic" + b"0" * 32, 415, "photo_type_not_supported"),
        (b"\xff\xd8\xff" + b"broken", 400, "photo_unreadable"),
    ],
)
def test_photo_checks(make: Any, codes: list, media: Path, data: bytes, status: int, code: str) -> None:
    parent = sign_in(make, codes, PARENT)
    response = parent.post("/api/auth/profile/avatar", files={"avatar_file": ("x", data, "image/jpeg")})
    assert response.status_code == status and response.json()["code"] == code
    assert list((media / "media" / "images").iterdir()) == []


def test_child_photo(make: Any, codes: list, db_factory: Any, media: Path) -> None:
    parent = sign_in(make, codes, PARENT)
    child_id = add_child(db_factory, profile_id(parent))
    webp = io.BytesIO()
    Image.new("RGB", (300, 500), (10, 200, 90)).save(webp, format="WEBP")
    files = {"avatar_file": ("kid.webp", webp.getvalue(), "image/webp")}
    response = parent.post(f"/api/child/{child_id}/avatar", files=files)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["avatar_art_id"] is None and body["access"] == "owner"
    path = _stored_file(media, body["avatar_url"])
    with Image.open(path) as saved:
        assert saved.size == (300, 300)

    helper, _ = join(make, codes, db_factory, parent, HELPER, role="GUARDIAN")
    assert helper.post(f"/api/child/{child_id}/avatar", files=files).status_code == 403
    assert helper.delete(f"/api/child/{child_id}/avatar").status_code == 403

    response = parent.put(f"/api/child/{child_id}/avatar/art", json={"art_id": "isla"})
    assert response.json()["avatar_art_id"] == "isla" and not path.exists()
    response = parent.delete(f"/api/child/{child_id}/avatar")
    assert response.json()["avatar_art_id"] is None
    assert response.json()["avatar_url"] == "media/images/default.jpeg"
    assert parent.delete("/api/child/99999/avatar").status_code == 404

    response = parent.patch(f"/api/child/{child_id}", data={"name": "Mia"})
    assert response.status_code == 200 and response.json()["name"] == "Mia"
