import os
from typing import List, Optional, Tuple

from dotenv import load_dotenv

load_dotenv()


def _secret(name: str) -> str:
    raw = os.getenv(name)
    value = "" if raw is None else raw.strip()
    if len(value) < 32 or value == "enter-your-secret-key":
        raise RuntimeError(
            f"{name} must be at least 32 characters and must not be enter-your-secret-key"
        )
    return value


def _csv(name: str) -> Tuple[str, ...]:
    raw = os.getenv(name, "")
    items: List[str] = []
    for piece in raw.split(","):
        item = piece.strip()
        if item:
            items.append(item)
    return tuple(items)


def _stripped(name: str, default: str) -> str:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip()


_env_raw = os.getenv("ENV")
if _env_raw is None or _env_raw.strip() not in ("dev", "staging", "prod"):
    raise RuntimeError("ENV must be one of dev, staging, prod")
ENV: str = _env_raw.strip()

SECRET_KEY: str = _secret("SECRET_KEY")
JWT_SECRET_KEY: str = _secret("JWT_SECRET_KEY")
OTP_PEPPER: str = _secret("OTP_PEPPER")

_database_url = os.getenv("DATABASE_URL")
if _database_url is None or _database_url.strip() == "":
    raise RuntimeError("DATABASE_URL is missing")
DATABASE_URL: str = _database_url

ALLOWED_ORIGINS: Tuple[str, ...] = _csv("ALLOWED_ORIGINS")
ADMIN_ALLOWED_IPS: Tuple[str, ...] = _csv("ADMIN_ALLOWED_IPS")
INVITE_LINK_BASE_URL: str = _stripped("INVITE_LINK_BASE_URL", "")
SENTRY_DSN: str = _stripped("SENTRY_DSN", "")
CLIENT_IP_HEADER: str = _stripped("CLIENT_IP_HEADER", "")

RESEND_API_KEY: Optional[str] = os.getenv("RESEND_API_KEY")
EMAIL_FROM: Optional[str] = os.getenv("EMAIL_FROM")

R2_ACCESS_KEY_ID: str = _stripped("R2_ACCESS_KEY_ID", "")
R2_SECRET_ACCESS_KEY: str = _stripped("R2_SECRET_ACCESS_KEY", "")
R2_REGION: str = _stripped("R2_REGION", "auto") or "auto"
R2_BUCKET_NAME: str = _stripped("R2_BUCKET_NAME", "")
R2_ENDPOINT_URL: str = _stripped("R2_ENDPOINT_URL", "")
R2_ACCOUNT_ID: str = _stripped("R2_ACCOUNT_ID", "")
R2_ENABLED: Optional[str] = os.getenv("R2_ENABLED")
R2_PRESIGNED_URL_EXPIRY: str = _stripped("R2_PRESIGNED_URL_EXPIRY", "900")
