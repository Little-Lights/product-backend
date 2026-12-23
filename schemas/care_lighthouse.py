"""Lighthouse, allergy, emergency step and emergency contact request bodies."""
from typing import List, Literal, Optional

from pydantic import BaseModel, Field, field_validator

TalkArt = Literal["words", "pictures", "sentences", "speech"]
SEVERITY_CANON = {"mild": "Mild", "moderate": "Moderate", "severe": "Severe"}


def normalize_severity(value: str) -> str:
    canon = SEVERITY_CANON.get((value or "").strip().lower())
    if canon is None:
        raise ValueError("severity must be Mild, Moderate or Severe")
    return canon


class LoveItemIn(BaseModel):
    id: Optional[str] = Field(None, max_length=40)
    label: str = Field(..., min_length=1, max_length=80)


class CareRowIn(BaseModel):
    id: Optional[str] = Field(None, max_length=40)
    title: str = Field(..., min_length=1, max_length=120)
    detail: str = Field("", max_length=1000)


class TalkRowIn(BaseModel):
    id: Optional[str] = Field(None, max_length=40)
    title: str = Field(..., min_length=1, max_length=120)
    detail: str = Field("", max_length=1000)
    art: TalkArt = "words"


class PhraseRowIn(BaseModel):
    id: Optional[str] = Field(None, max_length=40)
    phrase: str = Field(..., min_length=1, max_length=200)
    meaning: str = Field("", max_length=400)


class LighthouseUpdate(BaseModel):
    bio: Optional[str] = Field(None, max_length=4000)
    things_loved: Optional[List[LoveItemIn]] = Field(None, max_length=40)
    sensory_and_comfort: Optional[List[CareRowIn]] = Field(None, max_length=40)
    daily_care_and_aids: Optional[List[CareRowIn]] = Field(None, max_length=40)
    communication: Optional[List[TalkRowIn]] = Field(None, max_length=40)
    phrases: Optional[List[PhraseRowIn]] = Field(None, max_length=40)
    talk_guidance: Optional[str] = Field(None, max_length=4000)
    gp_name: Optional[str] = Field(None, max_length=120)
    gp_phone: Optional[str] = Field(None, max_length=40)
    expected_updated_at: Optional[str] = Field(None, max_length=40)


class AllergyCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    severity: str = Field(..., min_length=1, max_length=20)
    note: str = Field("", max_length=2000)
    is_food_allergy: bool = True
    is_medicine_allergy: bool = False

    @field_validator("severity")
    @classmethod
    def _severity(cls, value: str) -> str:
        return normalize_severity(value)


class AllergyUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=120)
    severity: Optional[str] = Field(None, min_length=1, max_length=20)
    note: Optional[str] = Field(None, max_length=2000)
    is_food_allergy: Optional[bool] = None
    is_medicine_allergy: Optional[bool] = None

    @field_validator("severity")
    @classmethod
    def _severity(cls, value: Optional[str]) -> Optional[str]:
        return None if value is None else normalize_severity(value)


class EmergencyStepIn(BaseModel):
    text: str = Field(..., min_length=1, max_length=2000)


class EmergencyStepsReplace(BaseModel):
    steps: List[EmergencyStepIn] = Field(..., max_length=40)


class ContactCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    role: str = Field(..., min_length=1, max_length=40)
    phone: str = Field(..., min_length=1, max_length=40)
    clinic: Optional[str] = Field(None, max_length=120)
    sort_order: int = Field(0, ge=0, le=1000)


class ContactUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=80)
    role: Optional[str] = Field(None, min_length=1, max_length=40)
    phone: Optional[str] = Field(None, min_length=1, max_length=40)
    clinic: Optional[str] = Field(None, max_length=120)
    sort_order: Optional[int] = Field(None, ge=0, le=1000)
