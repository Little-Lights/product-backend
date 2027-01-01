from datetime import datetime
from typing import List, Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator


PlayMinutes = Literal[5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55, 60]


def _play_minutes(value: Optional[int]) -> Optional[int]:
    if value is None:
        return None
    if value < 5 or value > 60 or value % 5 != 0:
        raise ValueError("planned_minutes must be 5 to 60 in steps of 5")
    return value


class PlaySessionStart(BaseModel):
    child_id: int
    game_slug: Optional[str] = None
    lesson_id: Optional[int] = None
    mode: Literal["together", "hand_to_child"]
    planned_minutes: Optional[int] = None
    tz: Optional[str] = None

    @field_validator("planned_minutes")
    @classmethod
    def check_minutes(cls, value: Optional[int]) -> Optional[int]:
        return _play_minutes(value)

    @model_validator(mode="after")
    def one_target(self) -> "PlaySessionStart":
        has_game = bool(self.game_slug)
        has_lesson = self.lesson_id is not None
        if has_game == has_lesson:
            raise ValueError("Send exactly one of game_slug or lesson_id")
        return self


class AnswerEventIn(BaseModel):
    client_event_id: str = Field(..., min_length=1, max_length=64)
    question_key: str = Field(..., min_length=1, max_length=120)
    round_step: Optional[int] = Field(None, ge=1, le=5)
    stop_index: int
    level: int
    correct: bool
    used_hint: bool = False
    answered_at: datetime


class PlaySessionEvents(BaseModel):
    events: List[AnswerEventIn] = Field(default_factory=list)


class PlaySessionEnd(BaseModel):
    end_reason: Literal["completed", "time_up", "unlocked"]
    ended_at: datetime


class LearnSettingsUpdate(BaseModel):
    default_play_minutes: int

    @field_validator("default_play_minutes")
    @classmethod
    def check_minutes(cls, value: int) -> int:
        checked = _play_minutes(value)
        if checked is None:
            raise ValueError("default_play_minutes must be 5 to 60 in steps of 5")
        return checked


class GrownUpResetSend(BaseModel):
    pass


class GrownUpResetVerify(BaseModel):
    code: str
