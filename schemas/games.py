from pydantic import BaseModel, field_validator
from typing import List, Optional

from db.models import GameType


def _enum_name_or_value(enum_cls, value):
    if isinstance(value, str) and value in enum_cls.__members__:
        return enum_cls[value]
    return value


class OptionIn(BaseModel):
    text: str
    is_correct: bool = False


class QuestionIn(BaseModel):
    text: str
    hint: Optional[str] = None
    answer: Optional[str] = None
    letters: Optional[List[str]] = None
    options: Optional[List[OptionIn]] = None
    question_type: Optional[GameType] = None

    @field_validator("question_type", mode="before")
    @classmethod
    def parse_question_type(cls, value):
        if value in (None, ""):
            return None
        parsed = _enum_name_or_value(GameType, value)
        if parsed == GameType.HYBRID:
            raise ValueError("A question type cannot be HYBRID")
        return parsed


class GameCreate(BaseModel):
    game_type: Optional[GameType] = None
    questions: List[QuestionIn]

    @field_validator("game_type", mode="before")
    @classmethod
    def parse_type(cls, value):
        if value in (None, ""):
            return None
        return _enum_name_or_value(GameType, value)


class GameUpdate(BaseModel):
    questions: List[QuestionIn]


class AnswerIn(BaseModel):
    question_id: int
    option_id: Optional[int] = None
    text: Optional[str] = None
    used_hint: bool = False


class GameSubmit(BaseModel):
    child_id: int
    answers: List[AnswerIn]


class PlaySubmit(BaseModel):
    child_id: int
    skill_id: int
    answers: List[AnswerIn]


class MiniSubmit(BaseModel):
    child_id: int
    game_key: str
    won: bool = False


class MiniHint(BaseModel):
    child_id: int
    game_key: str
    ref_id: str
