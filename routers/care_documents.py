"""Care documents. Parents only: carers and therapists get 403.

Files are stored with save_attachment(..., "documents") and listed as
presigned URLs after the parent check.
"""
import io
from typing import Any, Dict, Optional, Tuple, Union

from fastapi import APIRouter, Depends, File, Form, UploadFile, status
from fastapi.responses import JSONResponse
from sqlalchemy import or_
from sqlalchemy.orm import Session

from db.models import CareDocument, User, _now, get_db
from routers.child import require_verified
from schemas.care_documents import DocumentUpdate
from utils.auth import get_current_user
from utils.care_access import require_care_child, require_care_editor
from utils.errors import error_response
from utils.file_handler import delete_file, get_file_url, save_attachment
from utils.notify import notify_circle, safe_notify

router = APIRouter(prefix="/api/care/children/{child_id}/documents")

CATEGORIES = ("School", "Therapy", "Medical", "Letters")
KINDS = ("pdf", "photo")


def _iso(value: Any) -> Optional[str]:
    return value.isoformat() if value else None


def _added_by_name(user: Any) -> str:
    profile = user.profile
    if profile is not None and profile.name:
        return profile.name
    return user.email or ""


def document_dict(row: Any) -> Dict[str, Any]:
    return {
        "id": row.id,
        "child_id": row.child_id,
        "title": row.title,
        "category": row.category,
        "source": row.source or "",
        "kind": row.kind,
        "file_url": get_file_url(row.file_key) if row.file_key else None,
        "size_bytes": row.size_bytes or 0,
        "page_count": row.page_count,
        "added_by_id": row.added_by_id,
        "added_by_name": row.added_by_name or "",
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
    }


def _parents_only(db: Session, user: Any, child_id: int) -> Union[Tuple[Any, str], JSONResponse]:
    loaded = require_care_child(db, user, child_id, permission="documents")
    if not isinstance(loaded, tuple):
        return loaded
    child, role = loaded
    denied = require_care_editor(role)
    if denied:
        return denied
    return child, role


def _save_failed(db: Session) -> JSONResponse:
    db.rollback()
    return error_response(status.HTTP_400_BAD_REQUEST, "Could not save that. Please try again.", "save_failed")


def _document(db: Session, child_id: int, doc_id: int) -> Any:
    return db.query(CareDocument).filter(CareDocument.id == doc_id, CareDocument.child_id == child_id).first()


def _pdf_page_count(data: bytes) -> Optional[int]:
    try:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        return len(reader.pages)
    except Exception:
        return None


@router.get("", response_model=None)
def list_documents(
    child_id: int,
    category: Optional[str] = None,
    q: Optional[str] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    loaded = require_care_child(db, current_user, child_id, permission="documents")
    if not isinstance(loaded, tuple):
        return loaded
    child, _role = loaded
    if category is not None and category not in CATEGORIES:
        return error_response(status.HTTP_400_BAD_REQUEST, "Unknown document category", "bad_category")
    query = db.query(CareDocument).filter(CareDocument.child_id == child.id)
    if category:
        query = query.filter(CareDocument.category == category)
    needle = (q or "").strip()
    if needle:
        like = f"%{needle}%"
        query = query.filter(or_(CareDocument.title.ilike(like), CareDocument.source.ilike(like)))
    rows: Any = query.order_by(CareDocument.created_at.desc(), CareDocument.id.desc()).all()
    return {"child_id": child.id, "documents": [document_dict(row) for row in rows]}


@router.post("", status_code=status.HTTP_201_CREATED, response_model=None)
async def create_document(
    child_id: int,
    title: str = Form(...),
    category: str = Form(...),
    source: str = Form(""),
    kind: str = Form(...),
    file: Optional[UploadFile] = File(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    loaded = _parents_only(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, _role = loaded
    title = (title or "").strip()
    source = (source or "").strip()
    if not title:
        return error_response(status.HTTP_400_BAD_REQUEST, "A document needs a title.", "title_required")
    if category not in CATEGORIES:
        return error_response(status.HTTP_400_BAD_REQUEST, "Unknown document category", "bad_category")
    if kind not in KINDS:
        return error_response(status.HTTP_400_BAD_REQUEST, "kind must be pdf or photo", "bad_kind")
    file_key = None
    size_bytes = 0
    page_count = None
    if file is not None and file.filename:
        data = await file.read()
        size_bytes = len(data)
        await file.seek(0)
        stored = await save_attachment(file, "documents")
        if not stored:
            return error_response(status.HTTP_400_BAD_REQUEST, "Could not save that file.", "save_failed")
        file_key = stored
        if kind == "pdf":
            page_count = _pdf_page_count(data)
    user: Any = current_user
    row = CareDocument(
        child_id=child.id,
        title=title,
        category=category,
        source=source,
        kind=kind,
        file_key=file_key,
        size_bytes=size_bytes,
        page_count=page_count,
        added_by_id=user.id,
        added_by_name=_added_by_name(user),
    )
    db.add(row)
    try:
        db.commit()
    except Exception:
        if file_key:
            delete_file(file_key)
        return _save_failed(db)
    db.refresh(row)
    safe_notify(
        notify_circle,
        db,
        child,
        skip_id=user.id,
        category="care",
        kind="document",
        title="New document",
        body=row.title,
        href=f"/(tabs)/care/documents/{row.id}",
        actor_id=user.id,
        data={"document_id": row.id},
    )
    return JSONResponse(document_dict(row), status_code=status.HTTP_201_CREATED)


@router.get("/{doc_id}", response_model=None)
def get_document(
    child_id: int,
    doc_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    loaded = require_care_child(db, current_user, child_id, permission="documents")
    if not isinstance(loaded, tuple):
        return loaded
    child, _role = loaded
    row = _document(db, child.id, doc_id)
    if row is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Document not found", "document_not_found")
    return document_dict(row)


@router.patch("/{doc_id}", response_model=None)
def update_document(
    child_id: int,
    doc_id: int,
    data: DocumentUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    loaded = _parents_only(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, _role = loaded
    row = _document(db, child.id, doc_id)
    if row is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Document not found", "document_not_found")
    changes = data.model_dump(exclude_unset=True)
    if not changes:
        return error_response(status.HTTP_400_BAD_REQUEST, "Nothing to change", "nothing_to_change")
    if "title" in changes:
        if changes["title"] is None or not str(changes["title"]).strip():
            return error_response(status.HTTP_400_BAD_REQUEST, "A document needs a title.", "title_required")
        row.title = changes["title"].strip()
    if "category" in changes:
        row.category = changes["category"]
    if "source" in changes:
        source = changes["source"]
        row.source = source.strip() if isinstance(source, str) else ""
    row.updated_at = _now()
    try:
        db.commit()
    except Exception:
        return _save_failed(db)
    db.refresh(row)
    return document_dict(row)


@router.delete("/{doc_id}", response_model=None)
def delete_document(
    child_id: int,
    doc_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    loaded = _parents_only(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, _role = loaded
    row = _document(db, child.id, doc_id)
    if row is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Document not found", "document_not_found")
    file_key = row.file_key
    db.delete(row)
    try:
        db.commit()
    except Exception:
        return _save_failed(db)
    if file_key:
        delete_file(file_key)
    return {"detail": "Document deleted", "id": doc_id}
