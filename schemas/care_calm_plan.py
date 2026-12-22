"""Calm plan request bodies."""
from typing import List, Optional

from pydantic import BaseModel, Field


class CalmSignIn(BaseModel):
    id: Optional[str] = Field(None, max_length=40)
    label: str = Field(..., min_length=1, max_length=120)
    icon: Optional[str] = Field(None, max_length=40)


class CalmHelpIn(BaseModel):
    id: Optional[str] = Field(None, max_length=40)
    title: str = Field(..., min_length=1, max_length=120)
    detail: str = Field("", max_length=1000)
    child_caption: str = Field("", max_length=200)
    icon: Optional[str] = Field(None, max_length=40)
    show_on_pip: bool = False


class CalmPhraseIn(BaseModel):
    id: Optional[str] = Field(None, max_length=40)
    phrase: str = Field(..., min_length=1, max_length=200)


class CalmPlanUpdate(BaseModel):
    signs: Optional[List[CalmSignIn]] = Field(None, max_length=40)
    what_helps: Optional[List[CalmHelpIn]] = Field(None, max_length=40)
    try_saying: Optional[List[CalmPhraseIn]] = Field(None, max_length=40)
    please_dont: Optional[str] = Field(None, max_length=4000)
