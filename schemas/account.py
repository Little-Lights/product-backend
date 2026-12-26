from typing import Optional

from pydantic import BaseModel, Field

CURRENT_PRIVACY_POLICY_VERSION = "2026-12"


class DeletionRequest(BaseModel):
    # Typing the account's own email is the "are you sure".
    confirm_email: str = Field(..., min_length=3, max_length=255)
    # Needed when other people are in this family: they lose access to it.
    acknowledge_family_removal: bool = False


class ConsentUpdate(BaseModel):
    privacy_policy_version: Optional[str] = Field(None, min_length=1, max_length=40)
    terms_agreed: Optional[bool] = None
    privacy_agreed: Optional[bool] = None
    data_processing_agreed: Optional[bool] = None
    product_updates_agreed: Optional[bool] = None
