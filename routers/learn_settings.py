"""Default play length for Learn > Games, stored per signed-in grown-up."""
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends

from db.models import LearnSettings, User, get_db
from routers.child import require_verified
from schemas.games_catalog import LearnSettingsUpdate
from sqlalchemy.orm import Session
from utils.auth import get_current_user

router = APIRouter(prefix="/api/me")


def _settings(db: Session, user_id: int) -> Any:
    row: Any = db.query(LearnSettings).filter(LearnSettings.user_id == user_id).first()
    if row is None:
        row = LearnSettings(
            user_id=user_id,
            default_play_minutes=15,
            timezone=None,
            updated_at=datetime.now(),
        )
        db.add(row)
        db.flush()
    return row


@router.get("/learn-settings", response_model=None)
def read_learn_settings(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    row = _settings(db, int(current_user.id))
    db.commit()
    return {"default_play_minutes": int(row.default_play_minutes or 15)}


@router.patch("/learn-settings", response_model=None)
def update_learn_settings(
    data: LearnSettingsUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    row = _settings(db, int(current_user.id))
    row.default_play_minutes = data.default_play_minutes
    row.updated_at = datetime.now()
    db.commit()
    db.refresh(row)
    return {"default_play_minutes": int(row.default_play_minutes)}
