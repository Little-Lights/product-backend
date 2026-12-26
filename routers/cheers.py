"""Cheers from grown-ups to the child (screen 25): a few words, a voice note or a short video.

Anyone in the child's family can send one. The child sees them in child mode
(GET list, POST seen). The sender or a parent can delete one.
Media: audio (m4a/mp4, mp3, aac, wav, ogg, webm) or video (mp4/mov, webm), up to 25 MB.
The file type is read from the bytes, not trusted from the name.
"""
import io
from datetime import datetime
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, File, Form, UploadFile, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session
from starlette.datastructures import Headers

from db.models import Cheer, Child, User, get_db
from routers.child import access_level, require_verified
from utils.auth import get_current_user
from utils.coins import iso
from utils.errors import error_response, rate_limited_response
from utils.member_permissions import member_has_permission
from utils.file_handler import delete_file, get_file_url, save_attachment
from utils.notify import notify_circle, safe_notify
from utils.rate_limit import hit

router = APIRouter(prefix="/api/cheers")

MAX_MEDIA_BYTES = 25 * 1024 * 1024
MANAGERS = ("owner", "parent")


class SeenBody(BaseModel):
    child_id: int


def sniff_media(data: bytes) -> Optional[tuple]:
    """(kind, mime, extension) from the first bytes, or None."""
    head = data[:16]
    if len(head) >= 12 and head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand in (b"M4A ", b"M4B "):
            return "audio", "audio/mp4", ".m4a"
        if brand == b"qt  ":
            return "video", "video/quicktime", ".mov"
        if brand in (b"heic", b"heix", b"heif", b"mif1", b"msf1", b"avif"):
            return None
        return "video", "video/mp4", ".mp4"
    if head[:4] == b"\x1a\x45\xdf\xa3":
        return "video", "video/webm", ".webm"
    if head[:3] == b"ID3" or (len(head) >= 2 and head[0] == 0xFF and head[1] in (0xFB, 0xF3, 0xF2)):
        return "audio", "audio/mpeg", ".mp3"
    if len(head) >= 2 and head[0] == 0xFF and head[1] in (0xF1, 0xF9):
        return "audio", "audio/aac", ".aac"
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return "audio", "audio/wav", ".wav"
    if head[:4] == b"OggS":
        return "audio", "audio/ogg", ".ogg"
    return None


def cheer_dict(db: Session, row: Any) -> Dict[str, Any]:
    sender: Any = db.query(User).filter(User.id == row.from_user).first() if row.from_user else None
    profile = sender.profile if sender else None
    return {
        "id": row.id,
        "child_id": row.child_id,
        "text": row.text,
        "media_url": get_file_url(row.media_url) if row.media_url else None,
        "media_kind": row.media_kind,
        "media_type": row.media_type,
        "from": {
            "user_id": sender.id if sender else None,
            "name": profile.name if profile else None,
            "avatar_url": get_file_url(profile.avatar_url) if profile and profile.avatar_url else None,
            "avatar_art_id": profile.avatar_art_id if profile else None,
        },
        "created_at": iso(row.created_at),
        "seen_at": iso(row.seen_at),
    }


def _access(db: Session, user: Any, child_id: int) -> tuple:
    child: Any = db.query(Child).filter(Child.id == child_id).first()
    if child is None:
        return None, None
    access = access_level(db, user, child)
    if access is None or not member_has_permission(db, user, child, "wins"):
        return child, None
    return child, access


@router.post("", status_code=status.HTTP_201_CREATED, response_model=None)
async def send_cheer(
    child_id: int = Form(...),
    text: Optional[str] = Form(None),
    media_file: Optional[UploadFile] = File(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Send a cheer: words, a voice note or a short video (at least one). Returns the whole cheer."""
    require_verified(current_user)
    child, access = _access(db, current_user, child_id)
    if child is None or access is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Child not found", "child_not_found")
    words = (text or "").strip() or None
    if words is not None and len(words) > 300:
        return error_response(status.HTTP_400_BAD_REQUEST, "Keep it under 300 letters.", "text_too_long")
    if words is None and media_file is None:
        return error_response(status.HTTP_400_BAD_REQUEST, "Add a few words, a voice note or a video.", "cheer_empty")
    limit = hit(db, f"cheer:user:{current_user.id}", 30, 3600)
    if not limit.allowed:
        return rate_limited_response(limit.retry_after)
    stored = kind = mime = None
    if media_file is not None:
        data = await media_file.read(MAX_MEDIA_BYTES + 1)
        if not data:
            return error_response(status.HTTP_400_BAD_REQUEST, "That file is empty.", "media_empty")
        if len(data) > MAX_MEDIA_BYTES:
            return error_response(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "That file is too big. The limit is 25 MB.", "media_too_large")
        found = sniff_media(data)
        if found is None:
            return error_response(
                status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Please send a voice note or a video (m4a, mp3, mp4, mov, webm).", "media_type_not_allowed"
            )
        kind, mime, ext = found
        upload = UploadFile(file=io.BytesIO(data), filename=f"cheer{ext}", headers=Headers({"content-type": mime}))
        saved = await save_attachment(upload, "audio" if kind == "audio" else "videos")
        if not saved:
            return error_response(status.HTTP_500_INTERNAL_SERVER_ERROR, "Could not save that. Please try again.", "save_failed")
        stored = saved.replace("\\", "/") if saved.startswith("media\\") else saved
    row = Cheer(child_id=child.id, from_user=current_user.id, text=words, media_url=stored, media_kind=kind, media_type=mime)
    db.add(row)
    db.commit()
    db.refresh(row)
    who = current_user.profile.name if current_user.profile and current_user.profile.name else "Someone"
    child_name = (child.name or "").split()[0] if child.name else "your child"
    safe_notify(
        notify_circle,
        db,
        child,
        skip_id=current_user.id,
        category="activity",
        kind="cheer",
        title="A cheer arrived",
        body=f"{who} sent a cheer for {child_name}.",
        href="/(tabs)/today",
        actor_id=current_user.id,
        data={"cheer_id": row.id},
    )
    return JSONResponse(cheer_dict(db, row), status_code=status.HTTP_201_CREATED)


@router.get("/children/{child_id}", response_model=None)
async def list_cheers(
    child_id: int,
    unseen: bool = False,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Cheers for the child, newest first. unseen=true for the ones not opened yet."""
    require_verified(current_user)
    child, access = _access(db, current_user, child_id)
    if child is None or access is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Child not found", "child_not_found")
    query = db.query(Cheer).filter(Cheer.child_id == child.id)
    if unseen:
        query = query.filter(Cheer.seen_at == None)  # noqa: E711
    rows: Any = query.order_by(Cheer.created_at.desc(), Cheer.id.desc()).limit(50).all()
    return {"child_id": child.id, "cheers": [cheer_dict(db, row) for row in rows]}


@router.post("/{cheer_id}/seen", response_model=None)
async def mark_seen(cheer_id: int, body: SeenBody, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """The child opened it. Safe to repeat."""
    require_verified(current_user)
    row: Any = db.query(Cheer).filter(Cheer.id == cheer_id).first()
    _, access = _access(db, current_user, row.child_id) if row is not None else (None, None)
    if row is None or access is None or row.child_id != body.child_id:
        return error_response(status.HTTP_404_NOT_FOUND, "Cheer not found", "cheer_not_found")
    if row.seen_at is None:
        row.seen_at = datetime.now()
        db.commit()
        db.refresh(row)
    return cheer_dict(db, row)


@router.delete("/{cheer_id}", response_model=None)
async def delete_cheer(cheer_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_verified(current_user)
    row: Any = db.query(Cheer).filter(Cheer.id == cheer_id).first()
    _, access = _access(db, current_user, row.child_id) if row is not None else (None, None)
    if row is None or access is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Cheer not found", "cheer_not_found")
    if access not in MANAGERS and row.from_user != current_user.id:
        return error_response(status.HTTP_403_FORBIDDEN, "Only the sender or a parent can delete this.", "not_your_cheer")
    media = row.media_url
    db.delete(row)
    db.commit()
    if media:
        delete_file(media)
    return {"detail": "Cheer deleted", "id": cheer_id}
