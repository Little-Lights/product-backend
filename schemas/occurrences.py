from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, Field


class OccurrenceUpsert(BaseModel):
    child_id: int
    day_item_id: int
    on_date: date
    state: Literal["DONE", "SKIPPED"]
    help: Optional[Literal["HIMSELF", "LITTLE_HELP", "TOGETHER", "NOT_TODAY"]] = None
    note: Optional[str] = Field(None, max_length=300)
    win: bool = False
