"""Safe foods, mealtime tips and daily meal check-in request bodies."""
from typing import Literal, Optional

from pydantic import BaseModel, Field

MealFeeling = Literal["ate_comfortably", "a_few_bites", "tricky_today"]


class SafeFoodCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    note: Optional[str] = Field(None, max_length=2000)


class SafeFoodUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=120)
    note: Optional[str] = Field(None, max_length=2000)


class MealtimeTipCreate(BaseModel):
    text: str = Field(..., min_length=1, max_length=2000)


class MealtimeTipUpdate(BaseModel):
    text: Optional[str] = Field(None, min_length=1, max_length=2000)


class MealCheckInPut(BaseModel):
    feeling: MealFeeling
