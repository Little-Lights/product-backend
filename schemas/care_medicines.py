"""Medicine catalogue and dose log request bodies."""
from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field

ScheduleType = Literal["daily", "as_needed"]


class MedicineCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    dose: str = Field(..., min_length=1, max_length=120)
    schedule_type: ScheduleType
    scheduled_time: Optional[str] = Field(None, max_length=40)
    max_in_24h: int = Field(1, ge=1, le=48)
    prescribed_by: Optional[str] = Field(None, max_length=120)
    notify_parents: bool = True
    show_on_lighthouse: bool = True
    icon_key: str = Field("medicine", min_length=1, max_length=40)


class MedicineUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=120)
    dose: Optional[str] = Field(None, min_length=1, max_length=120)
    schedule_type: Optional[ScheduleType] = None
    scheduled_time: Optional[str] = Field(None, max_length=40)
    max_in_24h: Optional[int] = Field(None, ge=1, le=48)
    prescribed_by: Optional[str] = Field(None, max_length=120)
    notify_parents: Optional[bool] = None
    show_on_lighthouse: Optional[bool] = None
    icon_key: Optional[str] = Field(None, min_length=1, max_length=40)
    archived: Optional[bool] = None


class DoseLogCreate(BaseModel):
    dose: Optional[str] = Field(None, max_length=120)
    logged_at: Optional[datetime] = None
    force: bool = False
