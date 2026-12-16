from pydantic import BaseModel, Field


class DeletionRequest(BaseModel):
    # Typing the account's own email is the "are you sure".
    confirm_email: str = Field(..., min_length=3, max_length=255)
    # Needed when other people are in this family: they lose access to it.
    acknowledge_family_removal: bool = False
