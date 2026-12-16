"""Test setup.

The app reads DATABASE_URL when it is imported, so it is set here, before any
app import, to an in-memory SQLite database. Tests never use the database in
.env and can never reach a remote server. The one test that needs Postgres
builds its own throwaway database next to the local one (see
test_migrations.py) and refuses any host other than localhost.

No real email is ever sent: the Resend key is blanked and send_email is
replaced for every test.
"""
import os
from collections.abc import Iterator
from typing import Any

import pytest

os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["OTP_PEPPER"] = "test-only-pepper-" + "x" * 32
os.environ["RESEND_API_KEY"] = ""
os.environ["SESSION_SECRET_KEY"] = "test-only-session-secret-" + "y" * 32
os.environ["EMAIL_FROM"] = ""
# Photos are saved to a temp folder in tests, never to R2.
os.environ["R2_ENABLED"] = "false"
os.environ["R2_ACCESS_KEY_ID"] = ""
os.environ["R2_SECRET_ACCESS_KEY"] = ""


@pytest.fixture(scope="session")
def app(tmp_path_factory: pytest.TempPathFactory) -> Any:
    # main.py creates static/ and media/ and copies sqladmin files into
    # static/ relative to the working directory. Import it from a temp folder
    # so a test run never changes files in the repository.
    previous = os.getcwd()
    os.chdir(tmp_path_factory.mktemp("app"))
    try:
        from main import app as fastapi_app
    finally:
        os.chdir(previous)
    return fastapi_app


class Outbox(list):
    """(to, subject) for every email sent. .full keeps the HTML and text too; .real is the true send_email."""

    def __init__(self) -> None:
        super().__init__()
        self.full: list = []
        self.real: Any = None


@pytest.fixture(autouse=True)
def outbox(monkeypatch: pytest.MonkeyPatch) -> Iterator[Outbox]:
    import utils.email_sender as email_sender

    sent = Outbox()
    sent.real = email_sender.send_email

    def fake_send_email(to_email: str, subject: str, body: str, reply_to: Any = None, text: Any = None) -> bool:
        sent.append((to_email, subject))
        sent.full.append({"to": to_email, "subject": subject, "html": body, "text": text})
        return True

    monkeypatch.setattr(email_sender, "send_email", fake_send_email)
    yield sent
