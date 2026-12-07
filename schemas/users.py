from pydantic import BaseModel, Field, EmailStr
from datetime import datetime
from typing import Optional


class LoginModel(BaseModel):
    email: EmailStr
    password: str


class UserCreateModel(BaseModel):
    email: EmailStr
    password: str
    confirm_password: str = Field(exclude=True)
    name: Optional[str] = None
    invitation_code: Optional[str] = None


class ProfileUpdate(BaseModel):
    name: str = None

    class Config:
        arbitrary_types_allowed = True


class UserEmailUpdate(BaseModel):
    email: EmailStr


class UserPasswordChange(BaseModel):
    current_password: str
    new_password: str
    confirm_new_password: str = Field(exclude=True)


class EmailVerificationRequest(BaseModel):
    email: str
    otp: str

    class Config:
        json_schema_extra = {
            "example": {
                "email": "user@example.com",
                "otp": "123456"
            }
        }


class ResendVerificationRequest(BaseModel):
    email: str

    class Config:
        json_schema_extra = {
            "example": {
                "email": "user@example.com"
            }
        }


class PasswordResetRequest(BaseModel):
    email: str

    class Config:
        json_schema_extra = {
            "example": {
                "email": "user@example.com"
            }
        }


class PasswordResetVerification(BaseModel):
    email: str
    otp: str
    new_password: str
    confirm_password: str

    class Config:
        json_schema_extra = {
            "example": {
                "email": "user@example.com",
                "otp": "123456",
                "new_password": "newpassword123",
                "confirm_password": "newpassword123"
            }
        }
