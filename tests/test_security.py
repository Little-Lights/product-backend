import base64
import json
import os
import subprocess
import tempfile
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
ADMIN_USER = "test-admin"
ADMIN_PASSWORD = "test-admin-password"


@pytest.fixture(scope="module")
def admin_hash(app: Any) -> str:
    from db.models import pwd_context

    return pwd_context.hash(ADMIN_PASSWORD)


@pytest.fixture
def admin_configured(monkeypatch: pytest.MonkeyPatch, admin_hash: str) -> None:
    monkeypatch.setenv("ADMIN_USERNAME", ADMIN_USER)
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", admin_hash)


def _client(app: Any) -> TestClient:
    # https, because the session cookie is marked Secure.
    return TestClient(app, base_url="https://testserver", follow_redirects=False)


def _is_login_redirect(response: Any) -> bool:
    return response.status_code in (302, 303, 307) and "/admin/login" in response.headers.get("location", "")


def test_admin_refuses_without_login(app: Any, admin_configured: None) -> None:
    client = _client(app)
    assert _is_login_redirect(client.get("/admin/"))
    assert _is_login_redirect(client.get("/admin/user/list"))
    assert client.get("/admin/login").status_code == 200


def test_admin_login_with_right_credentials(app: Any, admin_configured: None) -> None:
    client = _client(app)
    login = client.post("/admin/login", data={"username": ADMIN_USER, "password": ADMIN_PASSWORD})
    assert login.status_code in (302, 303), login.text
    assert client.get("/admin/").status_code == 200


def test_admin_login_with_wrong_credentials(app: Any, admin_configured: None) -> None:
    for username, password in ((ADMIN_USER, "wrong-password"), ("someone", ADMIN_PASSWORD)):
        client = _client(app)
        login = client.post("/admin/login", data={"username": username, "password": password})
        assert login.status_code == 400
        assert _is_login_redirect(client.get("/admin/"))


def test_admin_is_locked_when_credentials_are_not_set(
    app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ADMIN_USERNAME", raising=False)
    monkeypatch.delenv("ADMIN_PASSWORD_HASH", raising=False)
    client = _client(app)
    assert _is_login_redirect(client.get("/admin/"))
    login = client.post("/admin/login", data={"username": "", "password": ""})
    assert login.status_code == 400
    assert _is_login_redirect(client.get("/admin/"))


def test_user_session_does_not_open_admin(app: Any, admin_configured: None) -> None:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from db.models import Base, get_db

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)

    def override() -> Iterator[Any]:
        db = factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override
    try:
        client = _client(app)
        created = client.post(
            "/api/auth/create-user",
            json={"email": "user@example.com", "password": "user-password-1", "confirm_password": "user-password-1"},
        )
        assert created.status_code == 201
        assert client.get("/api/auth/user/me").status_code == 200
        assert _is_login_redirect(client.get("/admin/"))
        # Admin logout leaves the user's session alone.
        client.post("/admin/login", data={"username": ADMIN_USER, "password": ADMIN_PASSWORD})
        assert client.get("/admin/").status_code == 200
        client.get("/admin/logout")
        assert _is_login_redirect(client.get("/admin/"))
        assert client.get("/api/auth/user/me").status_code == 200
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def _session_payload(client: TestClient) -> dict:
    cookie = client.cookies.get("session_cookie")
    assert cookie
    data = cookie.split(".")[0]
    return json.loads(base64.b64decode(data + "=" * (-len(data) % 4)))


def test_admin_login_does_not_sign_in_as_a_user(app: Any, admin_configured: None) -> None:
    client = _client(app)
    client.post("/admin/login", data={"username": ADMIN_USER, "password": ADMIN_PASSWORD})
    payload = _session_payload(client)
    assert payload.get("admin_authenticated") is True
    assert "user_id" not in payload
    assert client.get("/api/auth/user/me").status_code == 401


def _import_main(extra_env: dict) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["SESSION_SECRET_KEY"] = ""  # overrides .env, which load_dotenv does not replace
    env.update({"DATABASE_URL": "sqlite:///:memory:", "PYTHONPATH": str(ROOT), **extra_env})
    return subprocess.run(  # noqa: S603
        [sys.executable, "-c", "import main"],
        # main.py copies files into ./static, so never import it with the repo as cwd.
        cwd=tempfile.mkdtemp(prefix="ll_import_main_"),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize("env_name", ["production", "prod"])
def test_app_refuses_to_start_in_production_without_secret(env_name: str) -> None:
    result = _import_main({"ENV": env_name})
    assert result.returncode != 0
    assert "SESSION_SECRET_KEY must be set" in result.stderr


def test_app_refuses_a_short_or_placeholder_secret() -> None:
    for bad in ("too-short", "enter-your-secret-key"):
        result = _import_main({"ENV": "production", "SESSION_SECRET_KEY": bad})
        assert result.returncode != 0
        assert "SESSION_SECRET_KEY must be set" in result.stderr


def test_app_starts_in_production_with_a_strong_secret() -> None:
    result = _import_main({"ENV": "production", "SESSION_SECRET_KEY": "p" * 48})
    assert result.returncode == 0, result.stderr[-1500:]


def test_secret_comes_from_env_not_source() -> None:
    source = (ROOT / "utils" / "auth.py").read_text(encoding="utf-8")
    assert "enter-your-secret-key" not in source
    assert "session_secret_key" in source
