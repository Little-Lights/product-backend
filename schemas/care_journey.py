"""Journey moment request bodies."""
from typing import Literal, Optional

from pydantic import BaseModel, Field

JourneyTag = Literal["Milestone", "From Today", "School", "Home", "Therapy", "Medical", "Progress"]


class JourneyCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=160)
    body: str = Field("", max_length=4000)
    tag: JourneyTag
    date_iso: str = Field(..., min_length=10, max_length=10)


class JourneyUpdate(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=160)
    body: Optional[str] = Field(None, max_length=4000)
    tag: Optional[JourneyTag] = None
    date_iso: Optional[str] = Field(None, min_length=10, max_length=10)
