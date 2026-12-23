"""Encrypt share tokens so parents can show the same QR again. Old rows stay null."""
import os
from typing import Optional

from itsdangerous import BadSignature, URLSafeSerializer

from utils.auth import SECRET_KEY

_SALT = "care-share-token"


def _serializer() -> URLSafeSerializer:
    return URLSafeSerializer(SECRET_KEY, salt=_SALT)


def encrypt_share_token(raw: str) -> str:
    return _serializer().dumps(raw)


def decrypt_share_token(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    try:
        loaded = _serializer().loads(value)
    except (BadSignature, TypeError, ValueError):
        return None
    return loaded if isinstance(loaded, str) and loaded else None


def share_public_url(token: str) -> str:
    base = (
        os.getenv("SHARE_LINK_BASE_URL")
        or os.getenv("PUBLIC_BASE_URL")
        or os.getenv("INVITE_LINK_BASE_URL")
        or ""
    ).strip().rstrip("/")
    path = f"/share/{token}"
    return f"{base}{path}" if base else path
