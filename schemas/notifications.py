from typing import Optional

from pydantic import BaseModel


class NotificationPrefsUpdate(BaseModel):
    push_enabled: Optional[bool] = None
    in_app_enabled: Optional[bool] = None
    email_enabled: Optional[bool] = None
    guardian: Optional[bool] = None
    learning: Optional[bool] = None
    calendar: Optional[bool] = None
    care: Optional[bool] = None
    safety: Optional[bool] = None
    activity: Optional[bool] = None
