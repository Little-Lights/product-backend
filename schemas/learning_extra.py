from typing import List, Optional

from pydantic import BaseModel, Field, field_validator

from db.models import TimeOfDay
from schemas.learning import _enum_name_or_value

DAYS = {"Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"}


class SkillCategoriesSet(BaseModel):
    """Every category the lesson belongs to. The main category_id is always kept in the list."""
    category_ids: List[int] = Field(..., max_length=20)


class ScheduleBulkCreate(BaseModel):
    child_id: int
    skill_ids: List[int] = Field(..., min_length=1, max_length=50)
    days: List[str]
    time_of_day: TimeOfDay

    @field_validator("time_of_day", mode="before")
    @classmethod
    def parse_time(cls, value):
        return _enum_name_or_value(TimeOfDay, value)

    @field_validator("days")
    @classmethod
    def parse_days(cls, value):
        if not value or any(day not in DAYS for day in value):
            raise ValueError("days must be Mon, Tue, Wed, Thu, Fri, Sat, Sun")
        return value


class HintUse(BaseModel):
    child_id: int


class AnswerCheck(BaseModel):
    child_id: int
    option_id: Optional[int] = None
    text: Optional[str] = Field(None, max_length=255)
