"""Pip's shop catalogue (copied from the app). The client never sends a price."""
from typing import Optional

SHOP = (
    {"id": "s-star", "name": "Star light", "cost": 3, "for": "room"},
    {"id": "s-rainhat", "name": "Rain hat", "cost": 2, "for": "pip"},
    {"id": "s-earmuffs", "name": "Ear defenders", "cost": 2, "for": "pip"},
    {"id": "s-bunting", "name": "Flags", "cost": 3, "for": "room"},
    {"id": "s-rug", "name": "Stripy rug", "cost": 4, "for": "room"},
    {"id": "s-plant", "name": "Plant", "cost": 2, "for": "room"},
)


def find_item(item_id: str) -> Optional[dict]:
    for item in SHOP:
        if item["id"] == item_id:
            return item
    return None
