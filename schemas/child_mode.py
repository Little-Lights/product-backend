from typing import Optional

from pydantic import BaseModel, Field


class PinSet(BaseModel):
    pin: str = Field(..., max_length=10)
    child_id: Optional[int] = None


class PinVerify(BaseModel):
    pin: str = Field(..., max_length=10)
    child_id: Optional[int] = None


class PinChange(BaseModel):
    current_pin: str = Field(..., max_length=10)
    new_pin: str = Field(..., max_length=10)
    child_id: Optional[int] = None


class PinForgotStart(BaseModel):
    child_id: Optional[int] = None


class PinForgotVerify(BaseModel):
    code: str = Field(..., max_length=10)


class PinForgotReset(BaseModel):
    code: str = Field(..., max_length=10)
    new_pin: str = Field(..., max_length=10)
    child_id: Optional[int] = None


class ChildModeStart(BaseModel):
    child_id: int


class ChildModeExit(BaseModel):
    pin: str = Field(..., max_length=10)
