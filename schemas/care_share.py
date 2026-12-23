"""Share link request bodies."""
from typing import Dict, Literal, Optional

from pydantic import BaseModel, Field, field_validator

ShareExpiry = Literal["24h", "7d", "until-revoked"]
SECTION_KEYS = ("about", "talks", "medical", "food", "calm", "daily", "medicines", "allergies", "seizure")


class ShareCreate(BaseModel):
    recipient: str = Field(..., min_length=1, max_length=120)
    expiry: ShareExpiry
    sections: Dict[str, bool] = Field(default_factory=dict)

    @field_validator("recipient")
    @classmethod
    def _recipient(cls, value: str) -> str:
        cleaned = (value or "").strip()
        if not cleaned:
            raise ValueError("recipient is required")
        return cleaned

    @field_validator("sections")
    @classmethod
    def _sections(cls, value: Optional[Dict[str, bool]]) -> Dict[str, bool]:
        raw = value or {}
        cleaned = {key: bool(raw.get(key)) for key in SECTION_KEYS}
        if not any(cleaned.values()):
            raise ValueError("at least one section must be enabled")
        return cleaned


class ShareUpdate(BaseModel):
    recipient: Optional[str] = Field(None, min_length=1, max_length=120)
    expiry: Optional[ShareExpiry] = None
    sections: Optional[Dict[str, bool]] = None

    @field_validator("recipient")
    @classmethod
    def _recipient(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("recipient is required")
        return cleaned

    @field_validator("sections")
    @classmethod
    def _sections(cls, value: Optional[Dict[str, bool]]) -> Optional[Dict[str, bool]]:
        if value is None:
            return None
        cleaned = {key: bool(value.get(key)) for key in SECTION_KEYS}
        if not any(cleaned.values()):
            raise ValueError("at least one section must be enabled")
        return cleaned
