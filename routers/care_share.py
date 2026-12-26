"""Care share links, the public read-only share page, and role-safe Care search.

Parents create and revoke links. The public GET /api/share/{token} needs no
cookie, is rate limited, and never returns documents, notes, journey or dose logs.
"""
import hashlib
import json
import secrets
from datetime import timedelta
from typing import Any, Dict, List, Optional, Tuple, Union

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy.orm import Session

from db.models import (
    CareAllergy,
    CareCalmPlan,
    CareCondition,
    CareDocument,
    CareEmergencyContact,
    CareEmergencyStep,
    CareJourneyMoment,
    CareLighthouse,
    CareMealtimeTip,
    CareMedicine,
    CareNote,
    CareSafeFood,
    CareShareLink,
    Child,
    User,
    _now,
    get_db,
)
from routers.care_calm_plan import calm_plan_payload
from routers.care_food import food_payload
from routers.care_lighthouse import allergy_dict, ensure_lighthouse_from_profile, lighthouse_payload
from routers.care_medicines import medicine_dict
from routers.care_seizure_plan import seizure_plan_payload
from routers.child import require_verified
from schemas.care_share import SECTION_KEYS, ShareCreate, ShareUpdate
from utils import rate_limit
from utils.auth import get_current_user
from utils.care_access import can_edit_care, require_care_child, require_care_editor
from utils.member_permissions import member_has_permission
from utils.care_events import log_care_event
from utils.errors import error_response, rate_limited_response
from utils.notify import notify_circle, safe_notify
from utils.share_page import share_ended_html, share_limited_html, share_page_html, wants_html
from utils.share_tokens import decrypt_share_token, encrypt_share_token, share_public_url

router = APIRouter(prefix="/api/care/children/{child_id}/shares")
public_router = APIRouter(prefix="/api/share")
page_router = APIRouter()
search_router = APIRouter(prefix="/api/care/children/{child_id}")

SHARE_LIMIT = (60, 300)
SECTION_LABELS = {
    "about": "About",
    "talks": "Talks",
    "medical": "Medical",
    "food": "Food",
    "calm": "Calm",
    "daily": "Daily care",
    "medicines": "Medicines",
    "allergies": "Allergies",
    "seizure": "Seizure plan",
}


def _iso(value: Any) -> Optional[str]:
    return value.isoformat() if value else None


def _creator_name(user: Any) -> str:
    profile = user.profile
    if profile is not None and profile.name:
        return profile.name
    return user.email or ""


def _token_hash(raw: str) -> str:
    return hashlib.sha256((raw or "").encode("utf-8")).hexdigest()


def _is_active(row: Any, at: Any = None) -> bool:
    moment = at or _now()
    if row.revoked_at is not None:
        return False
    if row.expires_at is not None and row.expires_at <= moment:
        return False
    return True


def share_dict(row: Any) -> Dict[str, Any]:
    token = decrypt_share_token(getattr(row, "token_encrypted", None))
    return {
        "id": row.id,
        "child_id": row.child_id,
        "recipient": row.recipient,
        "expiry": row.expiry,
        "sections": row.sections or {},
        "expires_at": _iso(row.expires_at),
        "revoked_at": _iso(row.revoked_at),
        "is_active": _is_active(row),
        "view_count": row.view_count or 0,
        "last_opened_at": _iso(row.last_opened_at),
        "created_at": _iso(row.created_at),
        "created_by_name": row.created_by_name or "",
        "url": share_public_url(token) if token else None,
        "token": token,
    }


def _parents_only(db: Session, user: Any, child_id: int) -> Union[Tuple[Any, str], JSONResponse]:
    loaded = require_care_child(db, user, child_id)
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


def _ended(html: bool = False):
    if html:
        return HTMLResponse(share_ended_html(), status_code=410, headers={"Cache-Control": "no-store"})
    return error_response(410, "This share link has ended", "share_link_ended")


def _expires_at(expiry: str) -> Any:
    now = _now()
    if expiry == "24h":
        return now + timedelta(hours=24)
    if expiry == "7d":
        return now + timedelta(days=7)
    return None


def _section_payload(db: Session, child_id: int, enabled: Dict[str, bool]) -> Dict[str, Any]:
    child: Any = db.query(Child).filter(Child.id == child_id).first()
    if child is not None:
        ensure_lighthouse_from_profile(db, child)
    light = lighthouse_payload(db, child_id, "parent")
    food = food_payload(db, child_id, "parent")
    calm = calm_plan_payload(db, child_id, "parent")
    medicines: Any = (
        db.query(CareMedicine)
        .filter(CareMedicine.child_id == child_id, CareMedicine.archived == False)  # noqa: E712
        .order_by(CareMedicine.id)
        .all()
    )
    medicine_allergies: Any = (
        db.query(CareAllergy)
        .filter(CareAllergy.child_id == child_id, CareAllergy.is_medicine_allergy == True)  # noqa: E712
        .order_by(CareAllergy.id)
        .all()
    )
    sections: Dict[str, Any] = {}
    if enabled.get("about"):
        sections["about"] = {
            "bio": light["bio"],
            "things_loved": light["things_loved"],
            "sensory_and_comfort": light["sensory_and_comfort"],
        }
    if enabled.get("talks"):
        sections["talks"] = {
            "communication": light["communication"],
            "phrases": light["phrases"],
            "talk_guidance": light["talk_guidance"],
        }
    if enabled.get("medical"):
        sections["medical"] = {
            "allergies": light["allergies"],
            "emergency_steps": light["emergency_steps"],
            "gp": light["gp"],
            "emergency_contacts": light["emergency_contacts"],
        }
    if enabled.get("food"):
        sections["food"] = {
            "safe_foods": food["safe_foods"],
            "mealtime_tips": food["mealtime_tips"],
            "food_allergies": food["food_allergies"],
        }
    if enabled.get("calm"):
        sections["calm"] = {
            "signs": calm["signs"],
            "what_helps": calm["what_helps"],
            "try_saying": calm["try_saying"],
            "please_dont": calm["please_dont"],
        }
    if enabled.get("daily"):
        sections["daily"] = {"daily_care_and_aids": light["daily_care_and_aids"]}
    if enabled.get("medicines"):
        sections["medicines"] = {
            "medicines": [medicine_dict(row) for row in medicines],
            "medicine_allergies": [allergy_dict(row) for row in medicine_allergies],
        }
    if enabled.get("allergies"):
        allergy_rows: Any = (
            db.query(CareAllergy).filter(CareAllergy.child_id == child_id).order_by(CareAllergy.id).all()
        )
        condition_rows: Any = (
            db.query(CareCondition)
            .filter(CareCondition.child_id == child_id)
            .order_by(CareCondition.sort_order, CareCondition.id)
            .all()
        )
        sections["allergies"] = {
            "allergies": [allergy_dict(row) for row in allergy_rows],
            "conditions": [
                {
                    "id": row.id,
                    "name": row.name,
                    "note": row.note or "",
                    "kind": row.kind or "condition",
                }
                for row in condition_rows
            ],
        }
    if enabled.get("seizure"):
        plan = seizure_plan_payload(db, child_id, "parent")
        sections["seizure"] = {
            "exists": plan["exists"],
            "banner_title": plan["banner_title"],
            "banner_body": plan["banner_body"],
            "looks_like": plan["looks_like"],
            "steps": plan["steps"],
            "medicine_location": plan["medicine_location"],
            "rescue_medicine": plan["rescue_medicine"],
            "emergency_contacts": plan["emergency_contacts"],
        }
    return sections


def _public_updated_at(db: Session, child_id: int) -> Optional[str]:
    stamps = []
    light: Any = db.query(CareLighthouse).filter(CareLighthouse.child_id == child_id).first()
    calm: Any = db.query(CareCalmPlan).filter(CareCalmPlan.child_id == child_id).first()
    if light is not None and light.updated_at:
        stamps.append(light.updated_at)
    if calm is not None and calm.updated_at:
        stamps.append(calm.updated_at)
    if not stamps:
        return None
    return max(stamps).isoformat()


@router.get("", response_model=None)
def list_shares(
    child_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    loaded = _parents_only(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, _role = loaded
    rows: Any = (
        db.query(CareShareLink)
        .filter(CareShareLink.child_id == child.id)
        .order_by(CareShareLink.created_at.desc(), CareShareLink.id.desc())
        .all()
    )
    return {"child_id": child.id, "shares": [share_dict(row) for row in rows]}


@router.post("", status_code=status.HTTP_201_CREATED, response_model=None)
def create_share(
    child_id: int,
    data: ShareCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    loaded = _parents_only(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, _role = loaded
    raw_token = secrets.token_urlsafe(32)
    user: Any = current_user
    row = CareShareLink(
        child_id=child.id,
        token_hash=_token_hash(raw_token),
        recipient=data.recipient,
        expiry=data.expiry,
        sections=data.sections,
        expires_at=_expires_at(data.expiry),
        created_by_id=user.id,
        created_by_name=_creator_name(user),
        token_encrypted=encrypt_share_token(raw_token),
    )
    db.add(row)
    try:
        db.commit()
    except Exception:
        return _save_failed(db)
    db.refresh(row)
    safe_notify(
        notify_circle,
        db,
        child,
        skip_id=user.id,
        category="safety",
        kind="share_created",
        title="Care info shared",
        body=f"A share link was made for {row.recipient}.",
        href="/(tabs)/care/safety",
        actor_id=user.id,
        data={"share_id": row.id},
    )
    body = share_dict(row)
    body["token"] = raw_token
    return JSONResponse(body, status_code=status.HTTP_201_CREATED)


@router.patch("/{share_id}", response_model=None)
def update_share(
    child_id: int,
    share_id: int,
    data: ShareUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    loaded = _parents_only(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, _role = loaded
    row: Any = db.query(CareShareLink).filter(
        CareShareLink.id == share_id, CareShareLink.child_id == child.id
    ).first()
    if row is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Share link not found", "share_not_found")
    if not _is_active(row):
        return error_response(status.HTTP_409_CONFLICT, "This share link has ended", "share_link_ended")
    changes = data.model_dump(exclude_unset=True)
    if not changes:
        return error_response(status.HTTP_400_BAD_REQUEST, "Nothing to change", "nothing_to_change")
    if "recipient" in changes and changes["recipient"] is not None:
        row.recipient = changes["recipient"]
    if "expiry" in changes and changes["expiry"] is not None:
        row.expiry = changes["expiry"]
        row.expires_at = _expires_at(changes["expiry"])
    if "sections" in changes and changes["sections"] is not None:
        row.sections = changes["sections"]
    try:
        db.commit()
    except Exception:
        return _save_failed(db)
    db.refresh(row)
    return share_dict(row)


@router.post("/{share_id}/revoke", response_model=None)
def revoke_share(
    child_id: int,
    share_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    loaded = _parents_only(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, _role = loaded
    row: Any = db.query(CareShareLink).filter(
        CareShareLink.id == share_id, CareShareLink.child_id == child.id
    ).first()
    if row is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Share link not found", "share_not_found")
    if row.revoked_at is None:
        row.revoked_at = _now()
        try:
            db.commit()
        except Exception:
            return _save_failed(db)
        db.refresh(row)
        safe_notify(
            notify_circle,
            db,
            child,
            skip_id=current_user.id,
            category="safety",
            kind="share_revoked",
            title="Share link turned off",
            body=f"The link for {row.recipient} no longer works.",
            href="/(tabs)/care/safety",
            actor_id=current_user.id,
            data={"share_id": row.id},
        )
        log_care_event(
            db,
            child.id,
            current_user,
            "share_revoked",
            f"Share link for {row.recipient} turned off",
            share_id=row.id,
        )
    return share_dict(row)


def _read_share(token: str, request: Request, db: Session, html: bool):
    """Public. Rate limited. Ended links return 410 with no child or family data."""
    result = rate_limit.hit(
        db, rate_limit.ip_key("care_share", rate_limit.client_ip(request)), *SHARE_LIMIT
    )
    if not result.allowed:
        if html:
            return HTMLResponse(
                share_limited_html(),
                status_code=429,
                headers={"Cache-Control": "no-store", "Retry-After": str(result.retry_after)},
            )
        return rate_limited_response(result.retry_after)
    raw = (token or "").strip()
    row: Any = None
    if raw:
        row = db.query(CareShareLink).filter(CareShareLink.token_hash == _token_hash(raw)).first()
    if row is None or not _is_active(row):
        return _ended(html)
    child: Any = db.query(Child).filter(Child.id == row.child_id).first()
    if child is None:
        return _ended(html)
    row.view_count = (row.view_count or 0) + 1
    row.last_opened_at = _now()
    try:
        db.commit()
    except Exception:
        db.rollback()
        return _ended(html)
    if (row.view_count or 0) == 1:
        safe_notify(
            notify_circle,
            db,
            child,
            category="safety",
            kind="share_opened",
            title="Share link opened",
            body=f"{row.recipient} opened the care share link.",
            href="/(tabs)/care/safety",
            data={"share_id": row.id},
        )
    enabled = {key: bool((row.sections or {}).get(key)) for key in SECTION_KEYS}
    labels = [SECTION_LABELS[key] for key in SECTION_KEYS if enabled.get(key)]
    log_care_event(
        db,
        child.id,
        None,
        "share_opened",
        f"{row.recipient} opened Lighthouse",
        f"Viewed {', '.join(labels)}" if labels else "Viewed Lighthouse",
        share_id=row.id,
        actor_name_override=row.recipient or "",
    )
    first_name = (child.name or "").split()[0] if child.name else ""
    body = {
        "child": {
            "first_name": first_name,
            "age": child.age,
            "avatar_art_id": child.avatar_art_id,
        },
        "recipient": row.recipient,
        "expires_at": _iso(row.expires_at),
        "updated_at": _public_updated_at(db, child.id),
        "sections": _section_payload(db, child.id, enabled),
    }
    if html:
        return HTMLResponse(share_page_html(body), headers={"Cache-Control": "no-store"})
    return JSONResponse(body, headers={"Cache-Control": "no-store"})


@public_router.get("/{token}", response_model=None)
def read_share(token: str, request: Request, db: Session = Depends(get_db)):
    """Public JSON for the app. Browsers asking for HTML get the read-only Lighthouse page."""
    return _read_share(token, request, db, wants_html(request.headers.get("accept")))


@page_router.get("/share/{token}", response_model=None)
def read_share_page(token: str, request: Request, db: Session = Depends(get_db)):
    """Public read-only Lighthouse page for a carer opening the link."""
    return _read_share(token, request, db, True)


def _haystack(*parts: Any) -> str:
    bits = []
    for part in parts:
        if part is None:
            continue
        if isinstance(part, (dict, list)):
            bits.append(json.dumps(part, ensure_ascii=False))
        else:
            bits.append(str(part))
    return " ".join(bits).lower()


def _match(needle: str, *parts: Any) -> bool:
    return needle in _haystack(*parts)


def _hit(kind: str, item_id: Any, title: Any, detail: Any = "") -> Dict[str, Any]:
    return {"kind": kind, "id": item_id, "title": str(title or ""), "detail": str(detail or "")}


@search_router.get("/search", response_model=None)
def search_care(
    child_id: int,
    q: Optional[str] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Role-safe Care search. Documents stay with parents. Notes follow Care note privacy."""
    require_verified(current_user)
    loaded = require_care_child(db, current_user, child_id)
    if not isinstance(loaded, tuple):
        return loaded
    child, role = loaded
    needle = (q or "").strip().lower()
    results: List[Dict[str, Any]] = []
    if not needle:
        return {"child_id": child.id, "q": q or "", "results": results}

    can_passport = member_has_permission(db, current_user, child, "passport")
    can_wins = member_has_permission(db, current_user, child, "wins")
    can_documents = member_has_permission(db, current_user, child, "documents")
    can_notes = member_has_permission(db, current_user, child, "notes")

    if can_passport:
        ensure_lighthouse_from_profile(db, child)
        light: Any = db.query(CareLighthouse).filter(CareLighthouse.child_id == child.id).first()
        if light is not None:
            if _match(needle, light.bio, light.things_loved, light.sensory_and_comfort, light.talk_guidance, light.gp_name):
                results.append(_hit("lighthouse", light.id, "Lighthouse", light.bio or ""))
            if _match(needle, light.daily_care_and_aids, light.communication, light.phrases):
                results.append(_hit("lighthouse", light.id, "Lighthouse details", light.talk_guidance or ""))
        for row in db.query(CareAllergy).filter(CareAllergy.child_id == child.id).all():
            if _match(needle, row.name, row.severity, row.note):
                results.append(_hit("allergy", row.id, row.name, row.note or ""))
        for row in db.query(CareEmergencyStep).filter(CareEmergencyStep.child_id == child.id).all():
            if _match(needle, row.text):
                results.append(_hit("emergency_step", row.id, "Emergency step", row.text or ""))
        for row in db.query(CareEmergencyContact).filter(CareEmergencyContact.child_id == child.id).all():
            if _match(needle, row.name, row.role, row.phone):
                results.append(_hit("emergency_contact", row.id, row.name, row.phone or ""))
        for row in db.query(CareSafeFood).filter(CareSafeFood.child_id == child.id).all():
            if _match(needle, row.name, row.note):
                results.append(_hit("safe_food", row.id, row.name, row.note or ""))
        for row in db.query(CareMealtimeTip).filter(CareMealtimeTip.child_id == child.id).all():
            if _match(needle, row.text):
                results.append(_hit("mealtime_tip", row.id, "Mealtime tip", row.text or ""))
        for row in db.query(CareMedicine).filter(CareMedicine.child_id == child.id).all():
            if _match(needle, row.name, row.dose, row.prescribed_by, row.scheduled_time):
                results.append(_hit("medicine", row.id, row.name, row.dose or ""))
        calm: Any = db.query(CareCalmPlan).filter(CareCalmPlan.child_id == child.id).first()
        if calm is not None and _match(needle, calm.signs, calm.what_helps, calm.try_saying, calm.please_dont):
            results.append(_hit("calm_plan", calm.id, "Calm plan", calm.please_dont or ""))
    if can_wins:
        for row in db.query(CareJourneyMoment).filter(CareJourneyMoment.child_id == child.id).all():
            if _match(needle, row.title, row.body, row.tag):
                results.append(_hit("journey", row.id, row.title, row.body or ""))
    if can_documents:
        for row in db.query(CareDocument).filter(CareDocument.child_id == child.id).all():
            if _match(needle, row.title, row.category, row.source):
                results.append(_hit("document", row.id, row.title, row.source or ""))
    notes: List[Any] = []
    if can_notes:
        if can_edit_care(role):
            notes = db.query(CareNote).filter(CareNote.child_id == child.id).all()
        elif role == "therapist":
            notes = db.query(CareNote).filter(
                CareNote.child_id == child.id, CareNote.visibility == "parents_therapist"
            ).all()
    for row in notes:
        if _match(needle, row.title, row.body, row.tag):
            results.append(_hit("note", row.id, row.title, row.body or ""))
    return {"child_id": child.id, "q": q or "", "results": results}
