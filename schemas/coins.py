from datetime import date
from typing import Annotated, List, Literal, Optional

from pydantic import BaseModel, Field, StringConstraints, model_validator

UUID_PATTERN = r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"


ClientId = Annotated[str, StringConstraints(min_length=36, max_length=36, pattern=UUID_PATTERN)]


class CoinRequestCreate(BaseModel):
    id: ClientId
    child_id: int
    routine_id: Optional[int] = None
    day_item_id: Optional[int] = None
    on_date: date
    help_choice: Literal["SELF", "LITTLE", "TOGETHER"]

    @model_validator(mode="after")
    def one_source(self) -> "CoinRequestCreate":
        if self.routine_id is None and self.day_item_id is None:
            raise ValueError("Send routine_id or day_item_id")
        return self


class DecideBody(BaseModel):
    child_id: int
    decision: Literal["APPROVED", "NOT_YET"]
    via: Literal["PHONE", "TABLET_HOLD"]
    # A grown-up on their phone may correct how much help it took before paying. Never from child mode.
    help_choice: Optional[Literal["SELF", "LITTLE", "TOGETHER"]] = None


class ApproveAllBody(BaseModel):
    child_id: int
    ids: List[str] = Field(..., min_length=1, max_length=50)


class ShopBuy(BaseModel):
    id: ClientId
    child_id: int
    item_id: str = Field(..., min_length=1, max_length=40)


class PrefsUpdate(BaseModel):
    auto_approve: Optional[bool] = None
    goal_reward_id: Optional[int] = None
    wear: Optional[str] = Field(None, max_length=40)


class RewardCreate(BaseModel):
    child_id: int
    name: str = Field(..., min_length=1, max_length=40)
    pic: str = Field(..., min_length=1, max_length=40)
    cost: int = Field(..., ge=1, le=200)
    giver_label: str = Field(..., min_length=1, max_length=40)


class RewardUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=40)
    pic: Optional[str] = Field(None, min_length=1, max_length=40)
    cost: Optional[int] = Field(None, ge=1, le=200)
    giver_label: Optional[str] = Field(None, min_length=1, max_length=40)
    active: Optional[bool] = None


class TreatCreate(BaseModel):
    id: ClientId
    child_id: int
    reward_id: int
