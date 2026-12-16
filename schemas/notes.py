from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, Field


class NoteCreate(BaseModel):
    child_id: int
    kind: Literal["note", "win"] = "note"
    body: str = Field(..., min_length=1, max_length=4000)
    tag: Optional[str] = Field(None, max_length=40)
    skill_id: Optional[int] = None
    day_item_id: Optional[int] = None
    happened_on: Optional[date] = None
    visible_to_family: bool = True


class NoteUpdate(BaseModel):
    body: Optional[str] = Field(None, min_length=1, max_length=4000)
    tag: Optional[str] = Field(None, max_length=40)
    skill_id: Optional[int] = None
    day_item_id: Optional[int] = None
    happened_on: Optional[date] = None
    visible_to_family: Optional[bool] = None
