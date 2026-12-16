"""The signed-in grown-up's own photo: upload, remove, or pick a built-in drawing."""
from typing import Any, Dict

from fastapi import APIRouter, Depends, File, UploadFile, status
from sqlalchemy.orm import Session

from db.models import User, get_db
from schemas.family import AvatarArt
from utils.art_ids import ART_IDS
from utils.auth import get_current_user
from utils.errors import error_response
from utils.file_handler import delete_file, get_file_url
from utils.image_upload import PhotoError, store_photo
from utils.invites import DEFAULT_AVATAR

router = APIRouter(prefix="/api/auth/profile")


def _photo_dict(profile: Any) -> Dict[str, Any]:
    return {"avatar_url": get_file_url(profile.avatar_url), "avatar_art_id": profile.avatar_art_id}


def _save(db: Session, profile: Any, avatar_url: str, art_id: Any) -> Any:
    old = profile.avatar_url
    profile.avatar_url = avatar_url
    profile.avatar_art_id = art_id
    try:
        db.commit()
    except Exception:
        db.rollback()
        return error_response(status.HTTP_400_BAD_REQUEST, "Could not save that. Please try again.", "save_failed")
    if old and old != DEFAULT_AVATAR and old != avatar_url:
        delete_file(old)
    db.refresh(profile)
    return _photo_dict(profile)


@router.post("/avatar", response_model=None)
async def upload_profile_avatar(
    avatar_file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Upload your photo (JPEG, PNG or WebP, up to 8 MB). Stored square, without EXIF."""
    profile: Any = db.merge(current_user).profile
    try:
        stored = await store_photo(avatar_file)
    except PhotoError as exc:
        return error_response(exc.status_code, exc.detail, exc.code)
    result = _save(db, profile, stored, None)
    if profile.avatar_url != stored:
        delete_file(stored)
    return result


@router.delete("/avatar", response_model=None)
async def remove_profile_avatar(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    profile: Any = db.merge(current_user).profile
    return _save(db, profile, DEFAULT_AVATAR, None)


@router.put("/avatar/art", response_model=None)
async def set_profile_avatar_art(
    data: AvatarArt,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if data.art_id not in ART_IDS:
        return error_response(status.HTTP_400_BAD_REQUEST, "That picture isn't one of ours.", "unknown_art_id")
    profile: Any = db.merge(current_user).profile
    return _save(db, profile, DEFAULT_AVATAR, data.art_id)
