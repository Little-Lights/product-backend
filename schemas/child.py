from pydantic import BaseModel, EmailStr, field_validator
from datetime import date
from typing import List, Optional

from db.models import ChildCategory, GenderType, RoleType


def _enum_name_or_value(enum_cls, value):
    if isinstance(value, str) and value in enum_cls.__members__:
        return enum_cls[value]
    return value


class ChildCreate(BaseModel):
    name: str
    gender: Optional[GenderType] = None
    birth_date: Optional[date] = None
    categories: Optional[List[ChildCategory]] = None
    personalization_questions: Optional[dict] = None

    @field_validator("gender", mode="before")
    @classmethod
    def parse_gender(cls, value):
        return _enum_name_or_value(GenderType, value)


class InvitationCreate(BaseModel):
    email: EmailStr
    role: RoleType = RoleType.GUARDIAN
    child_id: Optional[int] = None

    @field_validator("role", mode="before")
    @classmethod
    def parse_role(cls, value):
        return _enum_name_or_value(RoleType, value)


class InvitationAccept(BaseModel):
    code: str
