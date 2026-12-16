"""Phase 8: the designed emails (sign-in code, invitation, join request).

Nothing is sent: conftest replaces send_email and keeps what would have gone out in outbox.full.
"""
import re
from datetime import timedelta
from collections.abc import Iterator
from typing import Any, Callable

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from tests.test_family import HELPER, PARENT, add_child, invite, profile_id, sign_in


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


def no_holes(mail: dict) -> None:
    for part in ("html", "text", "subject"):
        assert "{{" not in mail[part] and "}}" not in mail[part]


def ask(client: TestClient, name: str = "Auntie Jo", requester: str = HELPER, parent: str = PARENT) -> Any:
    return client.post(
        "/api/child/invitations/request",
        json={"requester_name": name, "requester_email": requester, "parent_email": parent},
    )


def test_sign_in_code_email_has_html_text_and_a_working_code(make: Any, outbox: Any) -> None:
    client = make()
    assert client.post("/api/auth/email/start", json={"email": PARENT}).status_code == 202
    mail = outbox.full[-1]
    no_holes(mail)
    code = re.search(r"\b(\d{6})\b", mail["text"]).group(1)  # type: ignore[union-attr]
    assert mail["to"] == PARENT and code in mail["subject"] and code in mail["html"] and code in mail["text"]
    assert "10 minutes" in mail["text"] and PARENT in mail["text"] and "<table" in mail["html"]
    done = client.post("/api/auth/email/verify", json={"email": PARENT, "code": code, "name": "Parent"})
    assert done.status_code == 200, done.text


def test_invite_email_has_role_child_first_name_link_and_expiry(make: Any, codes: list, db_factory: Any, outbox: Any) -> None:
    parent = sign_in(make, codes, PARENT)
    child_id = add_child(db_factory, profile_id(parent), name="Mia Rose")
    sent = invite(parent, HELPER, role="CARER", child_id=child_id)
    mail = outbox.full[-1]
    no_holes(mail)
    code = re.search(r"littlelights://i/(\d{6})", mail["text"]).group(1)  # type: ignore[union-attr]
    assert mail["to"] == HELPER and sent["email"] == HELPER
    assert f"littlelights://i/{code}" in mail["html"]  # an absolute link, in both parts
    assert "Carer" in mail["html"] and "Carer" in mail["text"]
    assert "Mia" in mail["html"] and "Rose" not in mail["html"] and "Rose" not in mail["text"]
    assert "24 hours" in mail["html"] and "24 hours" in mail["text"]
    assert HELPER in mail["text"]
    assert mail["subject"] == "Parent invited you to Little Lights"
    assert f"\n{code}\n" in mail["text"]  # the short code is the fallback


def test_invite_without_a_child_and_each_role(make: Any, codes: list, outbox: Any) -> None:
    parent = sign_in(make, codes, PARENT)
    wanted = {"PARENT": "Parent", "GUARDIAN": "Guardian", "FAMILY": "Family", "CARER": "Carer",
              "THERAPIST": "Therapist", "SCHOOL": "School", "EXTERNAL_ACCESS": "Visitor with limited access"}
    for index, (role, label) in enumerate(wanted.items()):
        invite(parent, f"person{index}@example.com", role=role)
        mail = outbox.full[-1]
        assert f"as {label}" in mail["html"] and f"Your role: {label}" in mail["text"]
        assert "their family" in mail["text"]


def test_link_base_comes_from_env(make: Any, codes: list, monkeypatch: pytest.MonkeyPatch, outbox: Any) -> None:
    parent = sign_in(make, codes, PARENT)
    monkeypatch.setenv("INVITE_LINK_BASE_URL", "https://links.example.test/")
    invite(parent, HELPER)
    code = re.search(r"https://links\.example\.test/i/(\d{6})", outbox.full[-1]["text"]).group(1)  # type: ignore[union-attr]
    assert f'href="https://links.example.test/i/{code}"' in outbox.full[-1]["html"]


def test_resend_sends_the_designed_email_with_the_new_code(make: Any, codes: list, outbox: Any) -> None:
    parent = sign_in(make, codes, PARENT)
    sent = invite(parent, HELPER, role="GUARDIAN")
    first = re.search(r"/i/(\d{6})", outbox.full[-1]["text"]).group(1)  # type: ignore[union-attr]
    assert parent.post(f"/api/child/invitations/{sent['id']}/resend").status_code == 200
    again = re.search(r"/i/(\d{6})", outbox.full[-1]["text"]).group(1)  # type: ignore[union-attr]
    no_holes(outbox.full[-1])
    assert re.fullmatch(r"\d{6}", again) and re.fullmatch(r"\d{6}", first)
    assert "Guardian" in outbox.full[-1]["html"] and outbox.full[-1]["to"] == HELPER


def test_join_request_email_and_approval_email(make: Any, codes: list, outbox: Any) -> None:
    parent = sign_in(make, codes, PARENT)
    before = len(outbox.full)
    assert ask(make(), name="Eve <b>&</b> Co").status_code == 202
    mail = outbox.full[before]
    no_holes(mail)
    assert mail["to"] == PARENT and mail["subject"] == "Someone asked to join your family on Little Lights"
    assert "Eve <b>&</b> Co" in mail["text"] and "<b>&</b>" not in mail["html"] and "&lt;b&gt;&amp;&lt;/b&gt;" in mail["html"]
    assert HELPER in mail["html"] and PARENT in mail["text"]
    request_id = parent.get("/api/child/invite-requests").json()["requests"][0]["id"]
    assert parent.post(f"/api/child/invite-requests/{request_id}/approve", json={"role": "FAMILY"}).status_code == 201
    approved = outbox.full[-1]
    assert approved["to"] == HELPER and "Family" in approved["html"] and "/i/" in approved["text"]


def test_html_is_escaped_text_and_subject_are_plain(make: Any, codes: list, db_factory: Any, outbox: Any) -> None:
    from utils.email_sender import send_invitation_email

    send_invitation_email("x@example.com", "123456", 'Ann <script>"&"\nBcc: evil@example.com', "Mia", None)
    mail = outbox.full[-1]
    assert "<script>" not in mail["html"] and "&lt;script&gt;" in mail["html"]
    assert "<script>" in mail["text"]
    assert "\n" not in mail["subject"] and "\r" not in mail["subject"]


def test_expiry_wording_follows_the_single_source(monkeypatch: pytest.MonkeyPatch, outbox: Any) -> None:
    import utils.expiry as expiry
    import utils.invites as invites
    from utils.email_sender import send_invitation_email, send_sign_in_code_email
    from utils.email_templates import human_duration

    assert [human_duration(timedelta(**kw)) for kw in (
        {"hours": 24}, {"hours": 1}, {"hours": 72}, {"minutes": 10}, {"minutes": 1}, {"hours": 36})
    ] == ["24 hours", "1 hour", "3 days", "10 minutes", "1 minute", "36 hours"]
    monkeypatch.setattr(invites, "INVITE_TTL", timedelta(hours=72))
    monkeypatch.setattr(expiry, "CODE_TTL", timedelta(minutes=15))
    send_invitation_email("x@example.com", "123456", "Ann", "Mia", None)
    assert "3 days" in outbox.full[-1]["text"] and "24 hours" not in outbox.full[-1]["text"]
    send_sign_in_code_email("x@example.com", "654321")
    assert "15 minutes" in outbox.full[-1]["text"]


def test_routes_and_emails_share_the_same_ttl_objects() -> None:
    import routers.email_auth as email_auth
    import utils.expiry as expiry

    assert email_auth.CODE_TTL is expiry.CODE_TTL


def test_render_refuses_a_missing_value() -> None:
    from utils.email_templates import render_email

    with pytest.raises(KeyError):
        render_email("sign-in-code", {"code": "123456"})


def test_real_send_uses_email_from_and_sends_a_text_part(monkeypatch: pytest.MonkeyPatch, outbox: Any) -> None:
    import utils.email_sender as email_sender

    sent: list = []
    monkeypatch.setattr(email_sender.resend.Emails, "send", lambda params: sent.append(params))
    monkeypatch.setenv("RESEND_API_KEY", "re_test_key")
    monkeypatch.setenv("EMAIL_FROM", "Little Lights <hello@example.test>")
    assert outbox.real("a@example.com", "Hi", "<p>Hi</p>", text="Hi") is True
    assert sent[0]["from"] == "Little Lights <hello@example.test>" and sent[0]["text"] == "Hi" and sent[0]["html"] == "<p>Hi</p>"
    monkeypatch.setenv("EMAIL_FROM", "")
    assert outbox.real("a@example.com", "Hi", "<p>Hi</p>") is False and len(sent) == 1


def test_main_verify_and_reset_emails_are_unchanged() -> None:
    import utils.email_sender as email_sender

    assert callable(email_sender.send_verification_email) and callable(email_sender.send_password_reset_email)
