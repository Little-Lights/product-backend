"""Settings read from .env: the session secret, the email sign-in code pepper
and the /admin login. Secrets come from .env only.
"""
import logging
import secrets
from typing import Optional, Tuple
import os

from dotenv import load_dotenv

load_dotenv()

ENV: str = (os.getenv("ENV") or "").strip()
# Header that carries the real client IP behind a proxy (for example on Render).
# Leave empty to use the connecting address.
CLIENT_IP_HEADER: str = (os.getenv("CLIENT_IP_HEADER") or "").strip()

logger = logging.getLogger("littlelights")

_PRODUCTION = ("production", "prod")
_PLACEHOLDER_SECRETS = ("enter-your-secret-key",)


def is_production() -> bool:
    return ENV.lower() in _PRODUCTION


def session_secret_key() -> str:
    """Key that signs the session cookie (SESSION_SECRET_KEY in .env).

    In production the app refuses to start without a strong key. In dev and
    tests a missing key gets a random one for this run only, so sessions end
    whenever the server restarts.
    """
    value = (os.getenv("SESSION_SECRET_KEY") or "").strip()
    if len(value) >= 32 and value not in _PLACEHOLDER_SECRETS:
        return value
    if is_production():
        raise RuntimeError(
            "SESSION_SECRET_KEY must be set in the environment to a random value of at least "
            "32 characters before starting in production."
        )
    logger.warning("SESSION_SECRET_KEY is missing or too short; using a random key for this run.")
    return secrets.token_urlsafe(48)


def admin_credentials() -> Optional[Tuple[str, str]]:
    """(ADMIN_USERNAME, ADMIN_PASSWORD_HASH) from .env, or None when /admin is locked."""
    username = (os.getenv("ADMIN_USERNAME") or "").strip()
    password_hash = (os.getenv("ADMIN_PASSWORD_HASH") or "").strip()
    if not username or not password_hash.startswith(("$2a$", "$2b$", "$2y$")):
        return None
    return username, password_hash


class NotConfiguredError(RuntimeError):
    pass


def otp_pepper() -> str:
    """Secret mixed into stored sign-in code hashes and rate-limit keys."""
    value = (os.getenv("OTP_PEPPER") or "").strip()
    if len(value) < 32:
        raise NotConfiguredError("OTP_PEPPER must be set in .env (at least 32 characters)")
    return value
