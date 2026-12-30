"""Load the Learn > Games catalogue. Safe to run more than once.

    python scripts/seed_learn_games.py

Rows are inserted or updated by slug, so a second run does not duplicate games.
"""
import os
import sys
from typing import Any, Dict, Iterable, List, Tuple

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy.orm.attributes import flag_modified  # noqa: E402

from db.models import GameTopic, LearnGame, LearnGameStop, SessionLocal  # noqa: E402

TOPICS: List[Tuple[str, str]] = [
    ("maths", "Maths"),
    ("reading-letters", "Reading & Letters"),
    ("shapes-space", "Shapes & Space"),
    ("everyday-skills", "Everyday Skills"),
    ("feelings-friends", "Feelings & Friends"),
    ("thinking-creative", "Thinking & Creative"),
    ("picture-world", "Picture World"),
]


def _title(slug: str) -> str:
    special = {
        "letters-a-z": "Letters A to Z",
        "at-home": "At Home",
        "body-parts": "Body Parts",
        "pips-picnic": "Pip's Picnic",
        "pips-shop": "Pip's Shop",
        "pips-path": "Pip's Path",
        "pips-maze": "Pip's Maze",
        "pips-clock": "Pip's Clock",
        "pips-secret-code": "Pip's Secret Code",
        "talk-with-pip": "Talk with Pip",
        "where-is-pip": "Where is Pip",
        "how-does-friend-feel": "How Does Friend Feel",
        "who-needs-help": "Who Needs Help",
        "what-comes-next": "What Comes Next",
        "float-or-sink": "Float or Sink",
        "mix-the-paints": "Mix the Paints",
        "story-time": "Story Time",
        "pack-for-the-weather": "Pack for the Weather",
        "big-small-letters": "Big and Small Letters",
        "build-a-word": "Build a Word",
        "first-letter": "First Letter",
        "first-words": "First Words",
        "rhyme-time": "Rhyme Time",
        "which-bowl-has-more": "Which Bowl Has More",
        "bigger-number": "Bigger Number",
        "missing-number": "Missing Number",
        "number-hop": "Number Hop",
        "fair-sharing": "Fair Sharing",
        "balance-it": "Balance It",
        "smallest-to-biggest": "Smallest to Biggest",
        "garden-jigsaw": "Garden Jigsaw",
        "shape-pictures": "Shape Pictures",
        "get-dressed": "Get Dressed",
        "brush-teeth": "Brush Teeth",
        "tidy-up": "Tidy Up",
        "what-helps": "What Helps",
        "take-turns": "Take Turns",
        "kind-choices": "Kind Choices",
        "count-with-pip": "Count with Pip",
        "letter-sounds": "Letter Sounds",
        "shape-match": "Shape Match",
        "my-day-order": "My Day Order",
        "feeling-faces": "Feeling Faces",
        "memory-garden": "Memory Garden",
    }
    if slug in special:
        return special[slug]
    return " ".join(part.capitalize() for part in slug.split("-"))


LIVE: List[Dict[str, Any]] = [
    {
        "slug": "count-with-pip",
        "topic": "maths",
        "name": "Count with Pip",
        "short_description": "Count apples up to 10",
        "kind": "pick_one",
        "is_path": True,
    },
    {
        "slug": "letter-sounds",
        "topic": "reading-letters",
        "name": "Letter Sounds",
        "short_description": "Hear a letter and pick it",
        "kind": "pick_one",
        "is_path": False,
    },
    {
        "slug": "shape-match",
        "topic": "shapes-space",
        "name": "Shape Match",
        "short_description": "Find the matching shape",
        "kind": "pick_one",
        "is_path": False,
    },
    {
        "slug": "my-day-order",
        "topic": "everyday-skills",
        "name": "My Day Order",
        "short_description": "Put the day in order",
        "kind": "order",
        "is_path": False,
    },
    {
        "slug": "feeling-faces",
        "topic": "feelings-friends",
        "name": "Feeling Faces",
        "short_description": "Name the feeling you see",
        "kind": "pick_one",
        "is_path": False,
    },
    {
        "slug": "memory-garden",
        "topic": "thinking-creative",
        "name": "Memory Garden",
        "short_description": "Find the matching pairs",
        "kind": "pairs",
        "is_path": False,
    },
]

COMING: Dict[str, List[str]] = {
    "maths": [
        "which-bowl-has-more", "bigger-number", "missing-number", "number-hop",
        "pips-picnic", "fair-sharing", "balance-it", "pips-shop",
    ],
    "reading-letters": [
        "guess", "spelling", "trace", "talk-with-pip", "first-letter", "first-words",
        "rhyme-time", "big-small-letters", "build-a-word",
    ],
    "shapes-space": [
        "pips-path", "smallest-to-biggest", "where-is-pip", "garden-jigsaw",
        "shape-pictures", "pips-maze",
    ],
    "everyday-skills": [
        "pips-clock", "get-dressed", "brush-teeth", "pack-for-the-weather", "tidy-up",
    ],
    "feelings-friends": [
        "how-does-friend-feel", "what-helps", "take-turns", "kind-choices", "who-needs-help",
    ],
    "thinking-creative": [
        "float-or-sink", "what-comes-next", "pips-secret-code", "mix-the-paints", "story-time",
    ],
    "picture-world": [
        "fruits", "vegetables", "animals", "vehicles", "colours", "body-parts",
        "at-home", "letters-a-z", "numbers",
    ],
}

LESSON_GAMES = {"guess", "spelling", "trace"}

# Level 1 shows apples, level 2 dots, level 3 numbers.
COUNT_SHOW = ["apples", "dots", "numbers"]

COUNT_STOPS: List[Tuple[int, str, str, str, Dict[str, Any]]] = [
    (1, "count-5", "Count to 5", "Counts apples up to 5", {"op": "count", "max": 5, "show": COUNT_SHOW}),
    (2, "quick-look", "Quick look", "Sees a small group for a moment", {"op": "subitize", "max": 5, "show": COUNT_SHOW, "hide_after_ms": 2000}),
    (3, "count-10", "Count to 10", "Counts apples up to 10", {"op": "count", "max": 10, "show": COUNT_SHOW}),
    (4, "numbers-20", "Numbers to 20", "Finds the next or previous number to 20", {"op": "next_prev", "max": 20, "show": COUNT_SHOW}),
    (5, "more-less", "More or less", "Compares two groups up to 10", {"op": "compare", "max": 10, "show": COUNT_SHOW}),
    (6, "make-10", "Make 10", "Finds what is needed to make 10", {"op": "make_ten", "show": COUNT_SHOW}),
    (7, "add-10", "Adding", "Adds two groups up to 10", {"op": "add", "max": 10, "show": COUNT_SHOW}),
    (8, "take-away-10", "Taking away", "Takes away from a group up to 10", {"op": "subtract", "max": 10, "show": COUNT_SHOW}),
    (9, "missing", "Missing number", "Finds the missing part of a sum", {"op": "missing_addend", "max": 10, "show": COUNT_SHOW}),
    (10, "add-sub-20", "Adding and taking away to 20", "Adds and takes away up to 20", {"op": "add_sub", "max": 20, "show": COUNT_SHOW}),
    (11, "sharing", "Story and sharing", "Shares a group in a short story", {"op": "share", "max": 12, "show": COUNT_SHOW}),
]


def _upsert_topic(db: Any, slug: str, name: str, sort_order: int) -> None:
    row: Any = db.query(GameTopic).filter(GameTopic.slug == slug).first()
    if row is None:
        db.add(GameTopic(slug=slug, name=name, sort_order=sort_order, icon_url=None))
        return
    row.name = name
    row.sort_order = sort_order


def _upsert_game(db: Any, data: Dict[str, Any]) -> None:
    row: Any = db.query(LearnGame).filter(LearnGame.slug == data["slug"]).first()
    values = {
        "topic_slug": data["topic_slug"],
        "name": data["name"],
        "short_description": data["short_description"],
        "kind": data["kind"],
        "tile_url": data["tile_url"],
        "sort_order": data["sort_order"],
        "min_age": data.get("min_age"),
        "max_age": data.get("max_age"),
        "status": data["status"],
        "uses_lessons": data["uses_lessons"],
        "is_path": data["is_path"],
    }
    if row is None:
        db.add(LearnGame(slug=data["slug"], **values))
        return
    for key, value in values.items():
        setattr(row, key, value)


def _rules_copy(rules: Dict[str, Any]) -> Dict[str, Any]:
    copied = dict(rules)
    show = copied.get("show")
    if isinstance(show, list):
        copied["show"] = list(show)
    return copied


def _upsert_stop(db: Any, game_slug: str, index: int, slug: str, title: str, parent_description: str, rules: Dict[str, Any]) -> None:
    row: Any = (
        db.query(LearnGameStop)
        .filter(LearnGameStop.game_slug == game_slug, LearnGameStop.stop_index == index)
        .first()
    )
    if row is None:
        db.add(LearnGameStop(
            game_slug=game_slug,
            stop_index=index,
            slug=slug,
            title=title,
            parent_description=parent_description,
            levels=3,
            rules=_rules_copy(rules),
        ))
        return
    row.slug = slug
    row.title = title
    row.parent_description = parent_description
    row.levels = 3
    row.rules = _rules_copy(rules)
    flag_modified(row, "rules")


def _games() -> Iterable[Dict[str, Any]]:
    live_slugs = {item["slug"] for item in LIVE}
    order_in_topic: Dict[str, int] = {}
    for item in LIVE:
        order_in_topic[item["topic"]] = order_in_topic.get(item["topic"], 0) + 1
        yield {
            "slug": item["slug"],
            "topic_slug": item["topic"],
            "name": item["name"],
            "short_description": item["short_description"],
            "kind": item["kind"],
            "tile_url": f"/static/games/{item['slug']}.png",
            "sort_order": order_in_topic[item["topic"]],
            "status": "live",
            "uses_lessons": False,
            "is_path": item["is_path"],
        }
    for topic, slugs in COMING.items():
        kind = "look_learn" if topic == "picture-world" else "pick_one"
        for slug in slugs:
            if slug in live_slugs:
                continue
            order_in_topic[topic] = order_in_topic.get(topic, 0) + 1
            name = _title(slug)
            yield {
                "slug": slug,
                "topic_slug": topic,
                "name": name,
                "short_description": f"Coming soon: {name}",
                "kind": kind if topic == "picture-world" else "pick_one",
                "tile_url": f"/static/games/{slug}.png",
                "sort_order": order_in_topic[topic],
                "status": "coming_soon",
                "uses_lessons": slug in LESSON_GAMES,
                "is_path": False,
            }


def seed(db: Any) -> Dict[str, int]:
    for index, (slug, name) in enumerate(TOPICS, start=1):
        _upsert_topic(db, slug, name, index)
    db.flush()
    games = list(_games())
    for game in games:
        _upsert_game(db, game)
    db.flush()
    for game in games:
        if game["slug"] == "count-with-pip":
            for index, slug, title, parent_description, rules in COUNT_STOPS:
                _upsert_stop(db, game["slug"], index, slug, title, parent_description, rules)
        else:
            _upsert_stop(db, game["slug"], 1, game["slug"], game["name"], game["short_description"], {})
    db.commit()
    return {
        "topics": db.query(GameTopic).count(),
        "games": db.query(LearnGame).count(),
        "stops": db.query(LearnGameStop).count(),
    }


def main() -> int:
    db = SessionLocal()
    try:
        print(seed(db))
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
