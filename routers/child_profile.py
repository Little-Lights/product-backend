"""Edit a child's profile with JSON. Main's PATCH /api/child/{child_id} (form data) is unchanged."""
from typing import Any

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from db.models import Child, User, get_db
from routers.care_lighthouse import sync_lighthouse_from_profile
from routers.child import child_dict, require_editor, require_verified
from schemas.child_profile import ChildDetailsUpdate
from utils.auth import get_current_user
from utils.errors import error_response

router = APIRouter(prefix="/api/child")


@router.patch("/{child_id}/details", response_model=None)
def update_child_details(
    child_id: int,
    data: ChildDetailsUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Name, birthday, pronouns, what they call you, story, loves and how they talk."""
    require_verified(current_user)
    child: Any = db.query(Child).filter(Child.id == child_id).first()
    if child is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Child not found", "child_not_found")
    access = require_editor(db, current_user, child)
    changes = data.model_dump(exclude_unset=True)
    if "name" in changes and changes["name"] is None:
        return error_response(status.HTTP_400_BAD_REQUEST, "A child needs a name.", "name_required")
    if not changes:
        return error_response(status.HTTP_400_BAD_REQUEST, "Nothing to change", "nothing_to_change")
    previous = {
        "story": child.story,
        "story_note": child.story_note,
        "loves": child.loves,
        "communication": child.communication,
        "communication_note": child.communication_note,
    }
    for field, value in changes.items():
        if isinstance(value, str):
            value = value.strip() or None
        setattr(child, field, value)
    try:
        db.commit()
    except Exception:
        db.rollback()
        return error_response(status.HTTP_400_BAD_REQUEST, "Could not save that. Please try again.", "save_failed")
    db.refresh(child)
    sync_lighthouse_from_profile(db, child, changes, previous, current_user.id)
    return child_dict(child, access)
