"""Care note request bodies. Separate from Add-sheet notes in schemas/notes.py."""
from typing import Literal, Optional

from pydantic import BaseModel, Field

CareNoteTag = Literal["School", "Therapy", "Home", "Food"]
CareNoteVisibility = Literal["parents", "parents_therapist"]


class CareNoteCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=160)
    body: str = Field("", max_length=4000)
    tag: CareNoteTag
    visibility: CareNoteVisibility = "parents"


class CareNoteUpdate(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=160)
    body: Optional[str] = Field(None, max_length=4000)
    tag: Optional[CareNoteTag] = None
    visibility: Optional[CareNoteVisibility] = None
