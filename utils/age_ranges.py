"""Fixed skill age bands. Studio picks one; the library stores age_min and age_max."""

from typing import Any, Dict, List, Optional, Tuple

AGE_RANGES: List[Dict[str, Any]] = [
    {"key": "2-5", "label": "Ages 2-5", "age_min": 2, "age_max": 5},
    {"key": "2-6", "label": "Ages 2-6", "age_min": 2, "age_max": 6},
    {"key": "3-6", "label": "Ages 3-6", "age_min": 3, "age_max": 6},
    {"key": "3-7", "label": "Ages 3-7", "age_min": 3, "age_max": 7},
    {"key": "4-7", "label": "Ages 4-7", "age_min": 4, "age_max": 7},
    {"key": "3-8", "label": "Ages 3-8", "age_min": 3, "age_max": 8},
    {"key": "6-9", "label": "Ages 6-9", "age_min": 6, "age_max": 9},
    {"key": "7-10", "label": "Ages 7-10", "age_min": 7, "age_max": 10},
    {"key": "8-12", "label": "Ages 8-12", "age_min": 8, "age_max": 12},
]

_BY_KEY = {item["key"]: item for item in AGE_RANGES}
_BY_SPAN = {(item["age_min"], item["age_max"]): item for item in AGE_RANGES}
DEFAULT_AGE_RANGE = "3-7"


def age_range_list() -> List[Dict[str, Any]]:
    return [dict(item) for item in AGE_RANGES]


def range_for_key(key: Optional[str]) -> Optional[Dict[str, Any]]:
    if not key:
        return None
    return _BY_KEY.get(str(key).strip())


def key_for_ages(age_min: Optional[int], age_max: Optional[int]) -> Optional[str]:
    if age_min is None or age_max is None:
        return None
    match = _BY_SPAN.get((int(age_min), int(age_max)))
    return match["key"] if match else None


def closest_range(age_min: Optional[int], age_max: Optional[int]) -> Dict[str, Any]:
    exact = key_for_ages(age_min, age_max)
    if exact:
        return dict(_BY_KEY[exact])
    if age_min is None or age_max is None:
        return dict(_BY_KEY[DEFAULT_AGE_RANGE])
    low, high = int(age_min), int(age_max)
    if low > high:
        low, high = high, low
    best = min(
        AGE_RANGES,
        key=lambda item: abs(item["age_min"] - low) + abs(item["age_max"] - high),
    )
    return dict(best)


def normalize_age_fields(payload: Dict[str, Any]) -> Dict[str, Any]:
    packed = dict(payload or {})
    chosen = range_for_key(packed.get("age_range"))
    if chosen is None:
        chosen = closest_range(packed.get("age_min"), packed.get("age_max"))
    packed["age_range"] = chosen["key"]
    packed["age_min"] = chosen["age_min"]
    packed["age_max"] = chosen["age_max"]
    return packed


def ages_from_key(key: Optional[str]) -> Tuple[int, int]:
    chosen = range_for_key(key) or _BY_KEY[DEFAULT_AGE_RANGE]
    return chosen["age_min"], chosen["age_max"]


def skill_fits_age(age: Optional[int], age_min: Optional[int], age_max: Optional[int]) -> bool:
    if age is None or age_min is None or age_max is None:
        return True
    return int(age_min) <= int(age) <= int(age_max)
