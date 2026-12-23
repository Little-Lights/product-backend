"""Observation log request bodies."""
from typing import Literal, Optional

from pydantic import BaseModel, Field

ObservationKind = Literal["daily", "weekly"]
Mood = Literal["Calm", "Happy", "Uneasy", "Upset", "Overwhelmed"]
Sleep = Literal["Slept well", "Restless", "Woke often", "Hard to settle"]
Communication = Literal[
    "Words",
    "Signs or gestures",
    "Pictures",
    "Needed lots of help",
    "Quieter than usual",
]
Meals = Literal["Ate well", "Ate some", "Refused most", "Needed help"]
Behaviour = Literal["Settled", "Needed extra support", "Distressed", "Hard to redirect"]


class ObservationCreate(BaseModel):
    kind: ObservationKind
    period_start: Optional[str] = Field(None, min_length=10, max_length=10)
    mood: Mood
    sleep: Sleep
    communication: Communication
    meals: Meals
    behaviour: Behaviour
    note: str = Field("", max_length=4000)


class ObservationUpdate(BaseModel):
    mood: Optional[Mood] = None
    sleep: Optional[Sleep] = None
    communication: Optional[Communication] = None
    meals: Optional[Meals] = None
    behaviour: Optional[Behaviour] = None
    note: Optional[str] = Field(None, max_length=4000)
