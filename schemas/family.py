from typing import Dict, Optional

from pydantic import BaseModel, EmailStr, Field, field_validator

from db.models import RoleType
from schemas.child import _enum_name_or_value
from utils.member_permissions import PERMISSION_KEYS


def _clean_text(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    value = " ".join(value.split())
    return value or None


class MemberUpdate(BaseModel):
    role: Optional[RoleType] = None
    label: Optional[str] = Field(None, max_length=80)
    permissions: Optional[Dict[str, bool]] = None
    reset_permissions: bool = False

    @field_validator("role", mode="before")
    @classmethod
    def parse_role(cls, value):
        return None if value is None else _enum_name_or_value(RoleType, value)

    @field_validator("label")
    @classmethod
    def clean_label(cls, value):
        return _clean_text(value)

    @field_validator("permissions")
    @classmethod
    def validate_permissions(cls, value):
        if value is None:
            return None
        unknown = [key for key in value if key not in PERMISSION_KEYS]
        if unknown:
            raise ValueError(f"Unknown permission key(s): {', '.join(unknown)}")
        return {key: bool(flag) for key, flag in value.items()}


class LeaveFamily(BaseModel):
    profile_id: int


class InviteRequestCreate(BaseModel):
    requester_name: str = Field(..., min_length=1, max_length=80)
    requester_email: EmailStr
    parent_email: EmailStr

    @field_validator("requester_name")
    @classmethod
    def clean_name(cls, value):
        cleaned = _clean_text(value)
        if not cleaned:
            raise ValueError("Please add your name")
        return cleaned


class InviteRequestApprove(BaseModel):
    role: RoleType = RoleType.GUARDIAN
    label: Optional[str] = Field(None, max_length=80)
    child_id: Optional[int] = None

    @field_validator("role", mode="before")
    @classmethod
    def parse_role(cls, value):
        return _enum_name_or_value(RoleType, value)

    @field_validator("label")
    @classmethod
    def clean_label(cls, value):
        return _clean_text(value)


class AvatarArt(BaseModel):
    art_id: str = Field(..., min_length=1, max_length=40)
