import re
from datetime import date
from typing import List, Literal, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field, field_validator

DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
TIME_RE = re.compile(r"^([01][0-9]|2[0-3]):[0-5][0-9]$")


def check_days(value: Optional[List[str]]) -> Optional[List[str]]:
    if value is None:
        return value
    if any(day not in DAYS for day in value):
        raise ValueError("days must be Mon, Tue, Wed, Thu, Fri, Sat, Sun")
    return [day for day in DAYS if day in value]


def check_time(value: Optional[str]) -> Optional[str]:
    if value is not None and not TIME_RE.match(value):
        raise ValueError("time_local must be HH:MM (24 hour)")
    return value


def check_zone(value: Optional[str]) -> Optional[str]:
    if value is None:
        return value
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError("timezone must be an IANA name such as Asia/Kolkata") from exc
    return value


class StepIn(BaseModel):
    id: Optional[int] = None  # keep an existing step (and its photo)
    text: str = Field(..., min_length=1, max_length=200)
    say: Optional[str] = Field(None, max_length=200)
    pic: Optional[str] = Field(None, max_length=40)


class RoutineCreate(BaseModel):
    child_id: int
    name: str = Field(..., min_length=1, max_length=80)
    pic: Optional[str] = Field(None, max_length=40)
    coins: int = Field(0, ge=0, le=100)
    bonus: int = Field(0, ge=0, le=10)
    help_level: Optional[str] = Field(None, max_length=20)
    steps: List[StepIn] = Field(default_factory=list, max_length=30)


class RoutineUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=80)
    pic: Optional[str] = Field(None, max_length=40)
    coins: Optional[int] = Field(None, ge=0, le=100)
    bonus: Optional[int] = Field(None, ge=0, le=10)
    help_level: Optional[str] = Field(None, max_length=20)


class StepsReplace(BaseModel):
    steps: List[StepIn] = Field(..., max_length=30)


Kind = Literal["ROUTINE", "REMINDER", "APPOINTMENT"]


class DayItemCreate(BaseModel):
    child_id: int
    kind: Kind
    title: str = Field(..., min_length=1, max_length=120)
    icon: Optional[str] = Field(None, max_length=40)
    detail: Optional[str] = Field(None, max_length=200)
    routine_id: Optional[int] = None
    days: Optional[List[str]] = None
    on_date: Optional[date] = None
    time_local: str
    timezone: str
    remind: bool = False
    remind_before_min: Optional[int] = Field(None, ge=0, le=7 * 24 * 60)
    location: Optional[str] = Field(None, max_length=200)
    with_name: Optional[str] = Field(None, max_length=120)
    notes: Optional[str] = Field(None, max_length=2000)
    who: Optional[List[int]] = Field(None, max_length=20)

    @field_validator("days")
    @classmethod
    def _days(cls, value):
        return check_days(value)

    @field_validator("time_local")
    @classmethod
    def _time(cls, value):
        return check_time(value)

    @field_validator("timezone")
    @classmethod
    def _zone(cls, value):
        return check_zone(value)


class DayItemUpdate(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=120)
    icon: Optional[str] = Field(None, max_length=40)
    detail: Optional[str] = Field(None, max_length=200)
    days: Optional[List[str]] = None
    on_date: Optional[date] = None
    time_local: Optional[str] = None
    timezone: Optional[str] = None
    remind: Optional[bool] = None
    remind_before_min: Optional[int] = Field(None, ge=0, le=7 * 24 * 60)
    location: Optional[str] = Field(None, max_length=200)
    with_name: Optional[str] = Field(None, max_length=120)
    notes: Optional[str] = Field(None, max_length=2000)
    who: Optional[List[int]] = Field(None, max_length=20)
    paused: Optional[bool] = None

    @field_validator("days")
    @classmethod
    def _days(cls, value):
        return check_days(value)

    @field_validator("time_local")
    @classmethod
    def _time(cls, value):
        return check_time(value)

    @field_validator("timezone")
    @classmethod
    def _zone(cls, value):
        return check_zone(value)


class PushTokenIn(BaseModel):
    token: str = Field(..., min_length=10, max_length=255)
    device_id: Optional[str] = Field(None, max_length=100)
    platform: Optional[Literal["ios", "android", "web"]] = None


class PushTokenOut(BaseModel):
    token: str = Field(..., min_length=10, max_length=255)
