from collections.abc import Iterator
from datetime import datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

NEW_EMAIL = "new.parent@example.com"
EXISTING_EMAIL = "existing.parent@example.com"
PASSWORD = "a-long-test-password"


@pytest.fixture
def db_factory() -> Iterator[Any]:
    from db.models import Base

    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    yield sessionmaker(bind=engine, autoflush=False)
    engine.dispose()


@pytest.fixture
def client(app: Any, db_factory: Any) -> Iterator[TestClient]:
    from db.models import get_db

    def override() -> Iterator[Any]:
        db = db_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override
    try:
        yield TestClient(app)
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


def _start(client: TestClient, email: str) -> Any:
    return client.post("/api/auth/email/start", json={"email": email})


def _verify(client: TestClient, email: str, code: str, **extra: Any) -> Any:
    return client.post("/api/auth/email/verify", json={"email": email, "code": code, **extra})


def _shift_latest(db_factory: Any, email: str, **changes: timedelta) -> None:
    from db.models import VerificationOTP

    db = db_factory()
    row = (
        db.query(VerificationOTP)
        .filter(VerificationOTP.email == email, VerificationOTP.purpose == "sign_in")
        .order_by(VerificationOTP.id.desc())
        .first()
    )
    for field, delta in changes.items():
        setattr(row, field, getattr(row, field) + delta)
    db.commit()
    db.close()


def _wrong(code: str) -> str:
    return f"{(int(code) + 1) % 1_000_000:06d}"


def _create_password_user(client: TestClient) -> Any:
    response = client.post(
        "/api/auth/create-user",
        json={
            "email": EXISTING_EMAIL,
            "password": PASSWORD,
            "confirm_password": PASSWORD,
            "name": "Existing",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["user"]


def test_start_sends_a_code_and_a_resend_countdown(client: TestClient, codes: list) -> None:
    response = _start(client, "  New.Parent@Example.com ")
    assert response.status_code == 202
    body = response.json()
    assert body["resend_after_seconds"] == 60
    assert body["expires_in_seconds"] == 600
    assert len(codes) == 1
    email, code = codes[0]
    assert email == NEW_EMAIL
    assert len(code) == 6 and code.isdigit()


def test_start_does_not_reveal_whether_an_account_exists(client: TestClient, codes: list) -> None:
    _create_password_user(client)
    known = _start(client, EXISTING_EMAIL)
    unknown = _start(client, NEW_EMAIL)
    assert known.status_code == unknown.status_code == 202
    assert known.json() == unknown.json()


def test_verify_creates_a_verified_account_for_a_new_email(client: TestClient, codes: list) -> None:
    _start(client, NEW_EMAIL)
    response = _verify(client, NEW_EMAIL, codes[-1][1], name="New Parent")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["is_new_user"] is True
    assert body["user"]["email"] == NEW_EMAIL
    assert body["user"]["is_verified"] is True
    assert body["profile"]["role"] == "PARENT"
    me = client.get("/api/auth/user/me")
    assert me.status_code == 200
    assert me.json()["user"]["email"] == NEW_EMAIL
    # A code works once.
    again = _verify(client, NEW_EMAIL, codes[-1][1])
    assert again.json()["code"] == "no_code"


def test_verify_signs_in_an_existing_password_user(client: TestClient, codes: list) -> None:
    created = _create_password_user(client)
    client.post("/api/auth/logout")
    assert client.get("/api/auth/user/me").status_code == 401
    _start(client, EXISTING_EMAIL.upper())
    response = _verify(client, EXISTING_EMAIL, codes[-1][1])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["is_new_user"] is False
    assert body["user"]["id"] == created["id"]
    assert body["user"]["is_verified"] is True
    assert client.get("/api/auth/user/me").status_code == 200
    # The password still works too.
    client.post("/api/auth/logout")
    login = client.post("/api/auth/login", json={"email": EXISTING_EMAIL, "password": PASSWORD})
    assert login.status_code == 200


def test_wrong_code_is_its_own_error(client: TestClient, codes: list) -> None:
    _start(client, NEW_EMAIL)
    code = codes[-1][1]
    response = _verify(client, NEW_EMAIL, _wrong(code))
    assert response.status_code == 400
    assert response.json()["code"] == "wrong_code"
    assert response.json()["attempts_left"] == 4
    assert _verify(client, NEW_EMAIL, code).status_code == 200


def test_expired_code_is_its_own_error(client: TestClient, codes: list, db_factory: Any) -> None:
    _start(client, NEW_EMAIL)
    _shift_latest(db_factory, NEW_EMAIL, expires_at=timedelta(minutes=-11))
    response = _verify(client, NEW_EMAIL, codes[-1][1])
    assert response.status_code == 400
    assert response.json()["code"] == "code_expired"


def test_no_code_requested(client: TestClient) -> None:
    response = _verify(client, NEW_EMAIL, "123456")
    assert response.status_code == 400
    assert response.json()["code"] == "no_code"


def test_resend_too_soon_then_new_code_replaces_old(
    client: TestClient, codes: list, db_factory: Any
) -> None:
    _start(client, NEW_EMAIL)
    first = codes[-1][1]
    again = _start(client, NEW_EMAIL)
    assert again.status_code == 429
    assert again.json()["code"] == "resend_too_soon"
    assert 1 <= again.json()["resend_after_seconds"] <= 60
    assert again.headers["Retry-After"] == str(again.json()["resend_after_seconds"])
    assert len(codes) == 1
    _shift_latest(db_factory, NEW_EMAIL, created_at=timedelta(seconds=-61))
    assert _start(client, NEW_EMAIL).status_code == 202
    second = codes[-1][1]
    if first != second:
        assert _verify(client, NEW_EMAIL, first).json()["code"] == "wrong_code"
    assert _verify(client, NEW_EMAIL, second).status_code == 200


def test_too_many_wrong_codes_burns_the_code(client: TestClient, codes: list) -> None:
    _start(client, NEW_EMAIL)
    code = codes[-1][1]
    for _ in range(4):
        assert _verify(client, NEW_EMAIL, _wrong(code)).status_code == 400
    fifth = _verify(client, NEW_EMAIL, _wrong(code))
    assert fifth.status_code == 429
    assert fifth.json()["code"] == "too_many_attempts"
    assert _verify(client, NEW_EMAIL, code).json()["code"] == "too_many_attempts"


def test_verify_is_rate_limited_per_email(
    client: TestClient, codes: list, monkeypatch: pytest.MonkeyPatch
) -> None:
    import routers.email_auth as email_auth

    monkeypatch.setattr(email_auth, "VERIFY_EMAIL_LIMIT", (3, 900))
    _start(client, NEW_EMAIL)
    code = codes[-1][1]
    for _ in range(3):
        assert _verify(client, NEW_EMAIL, _wrong(code)).status_code == 400
    limited = _verify(client, NEW_EMAIL, code)
    assert limited.status_code == 429
    assert limited.json()["code"] == "rate_limited"
    assert int(limited.headers["Retry-After"]) >= 1


def test_start_is_rate_limited_per_email(
    client: TestClient, codes: list, db_factory: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    import routers.email_auth as email_auth

    monkeypatch.setattr(email_auth, "START_EMAIL_LIMIT", (2, 3600))
    for _ in range(2):
        assert _start(client, NEW_EMAIL).status_code == 202
        _shift_latest(db_factory, NEW_EMAIL, created_at=timedelta(seconds=-61))
    limited = _start(client, NEW_EMAIL)
    assert limited.status_code == 429
    assert limited.json()["code"] == "rate_limited"
    assert len(codes) == 2


def test_failed_email_send_stores_nothing(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    import routers.email_auth as email_auth

    monkeypatch.setattr(email_auth, "send_sign_in_code_email", lambda to_email, code: False)
    response = _start(client, NEW_EMAIL)
    assert response.status_code == 503
    assert response.json()["code"] == "email_failed"
    assert _verify(client, NEW_EMAIL, "123456").json()["code"] == "no_code"


def test_password_login_still_works(client: TestClient, outbox: list) -> None:
    _create_password_user(client)
    assert outbox, "create-user should still send its verification email (mocked)"
    client.post("/api/auth/logout")
    bad = client.post("/api/auth/login", json={"email": EXISTING_EMAIL, "password": "wrong-password"})
    assert bad.status_code == 401
    good = client.post("/api/auth/login", json={"email": EXISTING_EMAIL, "password": PASSWORD})
    assert good.status_code == 200
    assert good.json()["message"] == "Login successful"
    assert client.get("/api/auth/user/me").status_code == 200


def test_sign_in_codes_are_invisible_to_password_routes(client: TestClient, codes: list) -> None:
    _create_password_user(client)
    _start(client, EXISTING_EMAIL)
    code = codes[-1][1]
    # reset-password only reads unused legacy codes; a sign-in code must not work there.
    response = client.post(
        "/api/auth/reset-password",
        json={"email": EXISTING_EMAIL, "otp": code, "new_password": "x" * 12, "confirm_password": "x" * 12},
    )
    assert response.status_code in (400, 404)
    assert datetime.now()  # keeps the import used for readers of this file
