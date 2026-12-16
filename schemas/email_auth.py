from typing import Optional

from pydantic import BaseModel, EmailStr, Field


class EmailStartRequest(BaseModel):
    email: EmailStr

    model_config = {"json_schema_extra": {"example": {"email": "user@example.com"}}}


class EmailVerifyRequest(BaseModel):
    email: EmailStr
    code: str = Field(pattern=r"^\d{6}$")
    # Used only when this email has no account yet (sign-up).
    name: Optional[str] = Field(default=None, max_length=100)
    invitation_code: Optional[str] = None

    model_config = {
        "json_schema_extra": {"example": {"email": "user@example.com", "code": "123456"}}
    }


class EmailStartResult(BaseModel):
    message: str
    resend_after_seconds: int
    expires_in_seconds: int


class SignedInUser(BaseModel):
    id: int
    email: str
    is_verified: bool


class SignedInProfile(BaseModel):
    id: int
    name: Optional[str] = None
    role: Optional[str] = None


class EmailVerifyResult(BaseModel):
    user: SignedInUser
    profile: SignedInProfile
    is_new_user: bool
    message: str


class EmailAuthError(BaseModel):
    detail: str
    code: str
    resend_after_seconds: Optional[int] = None
    retry_after_seconds: Optional[int] = None
    attempts_left: Optional[int] = None
