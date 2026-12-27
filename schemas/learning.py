from pydantic import BaseModel, field_validator
from typing import List, Optional

from db.models import FeedbackCategory, TimeOfDay


def _enum_name_or_value(enum_cls, value):
    if isinstance(value, str) and value in enum_cls.__members__:
        return enum_cls[value]
    return value


class SkillCreate(BaseModel):
    category_id: int
    title: str
    overview: str
    categories: Optional[List[str]] = None
    age_min: Optional[int] = None
    age_max: Optional[int] = None
    age_range: Optional[str] = None


class StepCreate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    categories: Optional[List[str]] = None


class ScheduleCreate(BaseModel):
    child_id: int
    skill_id: int
    days: List[str]
    time_of_day: TimeOfDay

    @field_validator("time_of_day", mode="before")
    @classmethod
    def parse_time(cls, value):
        return _enum_name_or_value(TimeOfDay, value)

    @field_validator("days")
    @classmethod
    def parse_days(cls, value):
        allowed = {"Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"}
        if not value or any(day not in allowed for day in value):
            raise ValueError("days must be Mon, Tue, Wed, Thu, Fri, Sat, Sun")
        return value


class ScheduleUpdate(BaseModel):
    days: Optional[List[str]] = None
    time_of_day: Optional[TimeOfDay] = None

    @field_validator("time_of_day", mode="before")
    @classmethod
    def parse_time(cls, value):
        return _enum_name_or_value(TimeOfDay, value)

    @field_validator("days")
    @classmethod
    def parse_days(cls, value):
        if value is None:
            return value
        allowed = {"Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"}
        if not value or any(day not in allowed for day in value):
            raise ValueError("days must be Mon, Tue, Wed, Thu, Fri, Sat, Sun")
        return value


class FeedbackCreate(BaseModel):
    category: FeedbackCategory
    feedback: str
    skill_id: Optional[int] = None
    step_id: Optional[int] = None

    @field_validator("category", mode="before")
    @classmethod
    def parse_category(cls, value):
        return _enum_name_or_value(FeedbackCategory, value)
