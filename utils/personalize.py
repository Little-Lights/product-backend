"""Home feed and next-lesson suggestions.

Hard filters first: age band, skip finished lessons, keep scheduled or
in-progress work at the top. A small model then ranks the remaining lessons
and writes one parent-facing reason. If the model is unavailable, the
heuristic order is used.
"""

from __future__ import annotations

import json
import os
import time
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from openai import OpenAI
from sqlalchemy.orm import Session, joinedload

from db.models import Child, Game, GameAttempt, ScheduleSkillChild, Skill
from routers.learning import skill_dict
from utils.age_ranges import skill_fits_age

_CACHE: Dict[str, Tuple[float, dict]] = {}
_CACHE_TTL = 6 * 60 * 60
_CLIENT = None


def _client() -> Optional[OpenAI]:
    global _CLIENT
    if not (os.getenv("OPENAI_API_KEY") or "").strip():
        return None
    if _CLIENT is None:
        _CLIENT = OpenAI()
    return _CLIENT


def _rank_model() -> str:
    return (os.getenv("OPENAI_RANK_MODEL") or "gpt-6-luna").strip()


def _first_name(child: Child) -> str:
    return (child.name or "").split()[0] if child.name else "your child"


def _loves(child: Child) -> List[str]:
    raw = child.loves or []
    if isinstance(raw, str):
        return [raw] if raw.strip() else []
    if isinstance(raw, dict):
        values = raw.get("items") or raw.get("loves") or raw.values()
        return [str(item).strip() for item in values if str(item).strip()]
    return [str(item).strip() for item in raw if str(item).strip()]


def _needs(child: Child) -> List[str]:
    raw = child.categories or []
    skip = {"No Known Conditions", "Prefer Not to Say", "NONE", "NO_ANSWER"}
    return [str(item).strip() for item in raw if str(item).strip() and str(item).strip() not in skip]


def _questions(child: Child) -> Any:
    return child.personalization_questions or {}


def _skill_item(skill: Skill, added: Set[int], done: Set[int], reason: str = "") -> Dict[str, Any]:
    item = skill_dict(skill)
    item["game_id"] = skill.game.id if skill.game else None
    item["question_count"] = len(skill.game.questions) if skill.game else 0
    item["added"] = skill.id in added
    item["done"] = skill.id in done
    item["reason"] = reason
    item["suggest_schedule"] = skill.id not in added and skill.id not in done
    return item


def _activity(db: Session, child_id: int) -> Tuple[Set[int], Set[int], List[Skill], int]:
    scheduled_rows = db.query(ScheduleSkillChild.skill_id).filter(ScheduleSkillChild.child_id == child_id).all()
    scheduled = {row[0] for row in scheduled_rows}
    attempts = (
        db.query(GameAttempt)
        .options(joinedload(GameAttempt.game).joinedload(Game.skill))
        .filter(GameAttempt.child_id == child_id)
        .order_by(GameAttempt.id.desc())
        .all()
    )
    done: Set[int] = set()
    started: List[Skill] = []
    seen: Set[int] = set()
    for attempt in attempts:
        skill = attempt.game.skill if attempt.game is not None else None
        if skill is None:
            continue
        if attempt.completed:
            done.add(skill.id)
        if skill.id not in seen:
            started.append(skill)
            seen.add(skill.id)
    return scheduled, done, started, len(attempts)


def _recent_category_ids(started: Sequence[Skill], scheduled_skills: Sequence[Skill]) -> Set[int]:
    ids: Set[int] = set()
    for skill in list(started)[:6] + list(scheduled_skills)[:6]:
        if skill.category_id:
            ids.add(skill.category_id)
        for value in skill.category_ids or []:
            ids.add(value)
    return ids


def _keyword_hit(skill: Skill, loves: Sequence[str]) -> Optional[str]:
    haystack = f"{skill.title} {skill.overview}".lower()
    for love in loves:
        token = love.lower().strip()
        if len(token) >= 3 and token in haystack:
            return love
    return None


def _heuristic_score(skill: Skill, child: Child, recent_categories: Set[int], loves: Sequence[str]) -> int:
    score = 0
    if child.age is not None and skill.age_min is not None and skill.age_max is not None:
        if skill.age_min <= child.age <= skill.age_max:
            score += 8
        mid = (skill.age_min + skill.age_max) / 2
        score += max(0, 4 - abs(mid - child.age))
    if skill.category_id in recent_categories:
        score += 5
    if _keyword_hit(skill, loves):
        score += 6
    return score


def _heuristic_reason(skill: Skill, child: Child, loves: Sequence[str], recent_titles: Sequence[str]) -> str:
    name = _first_name(child)
    love = _keyword_hit(skill, loves)
    if love:
        return f"Because {name} loves {love}."
    if child.age is not None and skill.age_min is not None and skill.age_max is not None:
        if recent_titles:
            return f"A next step after {recent_titles[0]}, for ages {skill.age_min}-{skill.age_max}."
        return f"A good fit for {name}, ages {skill.age_min}-{skill.age_max}."
    if recent_titles:
        return f"A next step after {recent_titles[0]}."
    return f"A calm lesson to try with {name}."


def _cache_key(child: Child, skill_ids: Sequence[int], attempt_count: int) -> str:
    loves = ",".join(_loves(child))
    needs = ",".join(_needs(child))
    return f"{child.id}:{child.age}:{loves}:{needs}:{attempt_count}:{','.join(str(i) for i in skill_ids)}"


def _luna_rank(child: Child, candidates: List[Skill], recent_titles: Sequence[str]) -> Dict[int, str]:
    client = _client()
    if client is None or not candidates:
        return {}
    payload = {
        "child": {
            "name": _first_name(child),
            "age": child.age,
            "loves": _loves(child),
            "needs": _needs(child),
            "notes": _questions(child),
            "recent_lessons": list(recent_titles)[:6],
        },
        "lessons": [
            {
                "id": skill.id,
                "title": skill.title,
                "overview": skill.overview,
                "category": skill.category.name if skill.category else "",
                "age_min": skill.age_min,
                "age_max": skill.age_max,
            }
            for skill in candidates
        ],
    }
    try:
        response = client.responses.create(
            model=_rank_model(),
            instructions=(
                "Rank children's practice lessons for one child. "
                "Return JSON only: {\"items\":[{\"id\":1,\"reason\":\"...\"}]}. "
                "Keep the best lessons first. Use every given lesson id once. "
                "Each reason is one short sentence a parent can read. "
                "Use the child's name, age, loves, or recent lessons when they fit. "
                "Do not diagnose, do not mention a condition as a deficit, and do not invent facts."
            ),
            input=json.dumps(payload),
        )
        text = getattr(response, "output_text", None) or ""
        start = text.find("{")
        end = text.rfind("}")
        if start < 0 or end < 0:
            return {}
        data = json.loads(text[start : end + 1])
        reasons = {}
        for item in data.get("items") or []:
            try:
                skill_id = int(item.get("id"))
            except (TypeError, ValueError):
                continue
            reason = str(item.get("reason") or "").strip()
            if skill_id and reason:
                reasons[skill_id] = reason
        return reasons
    except Exception:
        return {}


def build_feed(db: Session, child: Child, limit: int = 6) -> Dict[str, Any]:
    scheduled, done, started, attempt_count = _activity(db, child.id)
    skills = (
        db.query(Skill)
        .options(joinedload(Skill.game), joinedload(Skill.category))
        .order_by(Skill.title)
        .all()
    )
    by_id = {skill.id: skill for skill in skills}
    scheduled_skills = [by_id[skill_id] for skill_id in scheduled if skill_id in by_id]
    loves = _loves(child)
    recent_categories = _recent_category_ids(started, scheduled_skills)
    recent_titles = [skill.title for skill in started if skill.id in done][:3]

    continue_ids: List[int] = []
    for skill in scheduled_skills + started:
        if skill.id in done or skill.id in continue_ids:
            continue
        continue_ids.append(skill.id)

    candidates = [
        skill
        for skill in skills
        if skill.id not in done
        and skill.id not in continue_ids
        and skill_fits_age(child.age, skill.age_min, skill.age_max)
    ]
    candidates.sort(
        key=lambda skill: (-_heuristic_score(skill, child, recent_categories, loves), skill.title)
    )
    shortlist = candidates[:12]
    cache_key = _cache_key(child, [skill.id for skill in shortlist], attempt_count)
    cached = _CACHE.get(cache_key)
    now = time.time()
    ranked_reasons: Dict[int, str] = {}
    ranked_ids: List[int] = []
    if cached and now - cached[0] < _CACHE_TTL:
        ranked_ids = list(cached[1].get("ids") or [])
        ranked_reasons = dict(cached[1].get("reasons") or {})
    else:
        ranked_reasons = _luna_rank(child, shortlist, recent_titles)
        if ranked_reasons:
            ranked_ids = [skill.id for skill in shortlist if skill.id in ranked_reasons]
            ranked_ids += [skill.id for skill in shortlist if skill.id not in ranked_reasons]
        else:
            ranked_ids = [skill.id for skill in shortlist]
        _CACHE[cache_key] = (now, {"ids": ranked_ids, "reasons": ranked_reasons})

    recommended = []
    for skill_id in ranked_ids:
        skill = by_id.get(skill_id)
        if skill is None:
            continue
        reason = ranked_reasons.get(skill_id) or _heuristic_reason(skill, child, loves, recent_titles)
        recommended.append(_skill_item(skill, scheduled, done, reason))
        if len(recommended) >= limit:
            break

    continue_items = []
    for skill_id in continue_ids:
        skill = by_id.get(skill_id)
        if skill is None:
            continue
        if skill_id in scheduled:
            reason = f"Already on {_first_name(child)}'s week."
        else:
            reason = f"{_first_name(child)} started this and can finish it."
        continue_items.append(_skill_item(skill, scheduled, done, reason))

    headline = f"Picked for {_first_name(child)}"
    if child.age is not None:
        headline += f", age {child.age}"
    return {
        "child_id": child.id,
        "child_name": child.name,
        "age": child.age,
        "headline": headline,
        "continue": continue_items,
        "recommended": recommended,
    }


def next_skills(db: Session, child: Child, skill: Skill, limit: int = 2) -> List[Dict[str, Any]]:
    scheduled, done, started, _attempt_count = _activity(db, child.id)
    loves = _loves(child)
    recent_categories = _recent_category_ids(started, [])
    if skill.category_id:
        recent_categories.add(skill.category_id)
    rows = (
        db.query(Skill)
        .options(joinedload(Skill.game), joinedload(Skill.category))
        .filter(Skill.id != skill.id)
        .all()
    )
    candidates = [
        row
        for row in rows
        if row.id not in done and skill_fits_age(child.age, row.age_min, row.age_max)
    ]
    candidates.sort(
        key=lambda row: (
            0 if row.category_id == skill.category_id else 1,
            -_heuristic_score(row, child, recent_categories, loves),
            row.title,
        )
    )
    recent_titles = [skill.title]
    return [
        _skill_item(row, scheduled, done, _heuristic_reason(row, child, loves, recent_titles))
        for row in candidates[:limit]
    ]
