"""Live Learn > Games stops and packs, including studio-published instances."""
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from db.models import LearnGamePack, LearnGameStop


def catalog_stops(db: Session, game_slug: str) -> List[Any]:
    return (
        db.query(LearnGameStop)
        .filter(LearnGameStop.game_slug == game_slug)
        .order_by(LearnGameStop.stop_index)
        .all()
    )


def _live_packs(db: Session, game_slug: str, owner_user_id: Optional[int], kind: Optional[str] = None) -> List[Any]:
    query = db.query(LearnGamePack).filter(
        LearnGamePack.game_slug == game_slug,
        LearnGamePack.status == "live",
    )
    if kind:
        query = query.filter(LearnGamePack.kind == kind)
    rows = query.order_by(LearnGamePack.id).all()
    visible = []
    for row in rows:
        if row.scope == "catalog":
            visible.append(row)
        elif owner_user_id is not None and row.scope == "personal" and row.owner_user_id == owner_user_id:
            visible.append(row)
    return visible


def stop_dict(stop: Any) -> Dict[str, Any]:
    return {
        "index": int(stop.stop_index),
        "slug": stop.slug,
        "title": stop.title,
        "parent_description": stop.parent_description,
        "levels": int(stop.levels or 3),
        "rules": stop.rules or {},
    }


def stops_for_play(db: Session, game_slug: str, owner_user_id: Optional[int] = None) -> List[Dict[str, Any]]:
    rows = [stop_dict(stop) for stop in catalog_stops(db, game_slug)]
    if game_slug != "count-with-pip":
        return rows
    next_index = (max((row["index"] for row in rows), default=0) + 1)
    for pack in _live_packs(db, game_slug, owner_user_id, kind="stop"):
        if pack.scope != "personal":
            continue
        payload = pack.payload or {}
        rows.append({
            "index": next_index,
            "slug": pack.slug,
            "title": pack.title,
            "parent_description": pack.parent_description,
            "levels": int(payload.get("levels") or 3),
            "rules": payload.get("rules") or {},
        })
        next_index += 1
    return rows


def packs_for_play(db: Session, game_slug: str, owner_user_id: Optional[int] = None) -> List[Dict[str, Any]]:
    packs = []
    for pack in _live_packs(db, game_slug, owner_user_id):
        if pack.kind == "stop":
            continue
        packs.append({
            "id": pack.id,
            "kind": pack.kind,
            "slug": pack.slug,
            "title": pack.title,
            "parent_description": pack.parent_description,
            "scope": pack.scope,
            "payload": pack.payload or {},
        })
    return packs


class PlayStop:
    """Tiny stand-in so play sessions can read stop_index and levels like a LearnGameStop row."""

    def __init__(self, row: Dict[str, Any]):
        self.stop_index = int(row["index"])
        self.levels = int(row.get("levels") or 3)
        self.title = row.get("title") or ""
        self.parent_description = row.get("parent_description") or ""
        self.slug = row.get("slug") or ""
        self.rules = row.get("rules") or {}
