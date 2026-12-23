"""Medical history request bodies."""
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

ConditionKind = Literal["condition", "sensitivity"]


class ConditionCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    note: str = Field("", max_length=4000)
    kind: ConditionKind = "condition"
    sort_order: int = Field(0, ge=0, le=1000)

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        cleaned = (value or "").strip()
        if not cleaned:
            raise ValueError("name is required")
        return cleaned

    @field_validator("note")
    @classmethod
    def _note(cls, value: str) -> str:
        return (value or "").strip()


class ConditionUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=120)
    note: Optional[str] = Field(None, max_length=4000)
    kind: Optional[ConditionKind] = None
    sort_order: Optional[int] = Field(None, ge=0, le=1000)

    @field_validator("name")
    @classmethod
    def _name(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("name is required")
        return cleaned

    @field_validator("note")
    @classmethod
    def _note(cls, value: Optional[str]) -> Optional[str]:
        return None if value is None else value.strip()


class VisitOutcomeUpdate(BaseModel):
    outcome: Optional[str] = Field(None, max_length=200)

    @field_validator("outcome")
    @classmethod
    def _outcome(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return value.strip()
