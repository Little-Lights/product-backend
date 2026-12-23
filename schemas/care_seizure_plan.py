"""Seizure plan request bodies."""
from typing import List, Optional

from pydantic import BaseModel, Field, field_validator


class SeizureStepIn(BaseModel):
    title: str = Field(..., min_length=1, max_length=160)
    detail: str = Field("", max_length=1000)

    @field_validator("title")
    @classmethod
    def _title(cls, value: str) -> str:
        cleaned = (value or "").strip()
        if not cleaned:
            raise ValueError("step title is required")
        return cleaned

    @field_validator("detail")
    @classmethod
    def _detail(cls, value: str) -> str:
        return (value or "").strip()


class SeizurePlanReplace(BaseModel):
    banner_title: str = Field("", max_length=160)
    banner_body: str = Field("", max_length=240)
    looks_like: List[str] = Field(default_factory=list, max_length=20)
    steps: List[SeizureStepIn] = Field(default_factory=list, max_length=10)
    medicine_location: str = Field("", max_length=4000)
    rescue_medicine_id: Optional[int] = None

    @field_validator("banner_title", "banner_body", "medicine_location")
    @classmethod
    def _trim(cls, value: str) -> str:
        return (value or "").strip()

    @field_validator("looks_like")
    @classmethod
    def _looks_like(cls, value: List[str]) -> List[str]:
        cleaned = []
        for item in value or []:
            text = str(item).strip()
            if text:
                cleaned.append(text[:200])
        return cleaned
