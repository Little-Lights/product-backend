"""The child's profile fields from the design: pronouns, what they call you, story, loves, how they talk."""
from datetime import date
from typing import Annotated, List, Optional

from pydantic import BaseModel, Field, StringConstraints

Pick = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
Picks = Optional[List[Pick]]


class ChildDetailsUpdate(BaseModel):
    """Send only what changed. null clears a field (except name)."""
    name: Optional[str] = Field(None, min_length=1, max_length=80)
    birth_date: Optional[date] = None
    pronouns: Optional[str] = Field(None, max_length=40)
    calls_you: Optional[str] = Field(None, max_length=40)
    story: Picks = Field(None, max_length=30)
    story_note: Optional[str] = Field(None, max_length=1000)
    loves: Picks = Field(None, max_length=30)
    communication: Picks = Field(None, max_length=30)
    communication_note: Optional[str] = Field(None, max_length=1000)
