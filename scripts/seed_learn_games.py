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
    ("thinking-creative", "Thinking & Creative"),
    ("picture-world", "Picture World"),
]

# Topic rows stay in the table so LearnGame.topic_slug FKs remain valid.
# GameTopic has no visibility flag; games on these topics are marked hidden.
HIDDEN_TOPICS: List[Tuple[str, str]] = [
    ("everyday-skills", "Everyday Skills"),
    ("feelings-friends", "Feelings & Friends"),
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
        "slug": "which-bowl-has-more",
        "topic": "maths",
        "name": "Which Bowl Has More?",
        "short_description": "Compare two bowls",
        "kind": "pick_one",
        "is_path": False,
    },
    {
        "slug": "bigger-number",
        "topic": "maths",
        "name": "Bigger Number",
        "short_description": "Pick the larger stone",
        "kind": "pick_one",
        "is_path": False,
    },
    {
        "slug": "missing-number",
        "topic": "maths",
        "name": "Missing Number",
        "short_description": "Fill the gap in the line",
        "kind": "pick_one",
        "is_path": False,
    },
    {
        "slug": "number-hop",
        "topic": "maths",
        "name": "Number Hop",
        "short_description": "Hop between numbers",
        "kind": "pick_one",
        "is_path": False,
    },
    {
        "slug": "pips-picnic",
        "topic": "maths",
        "name": "Pip's Picnic",
        "short_description": "Count treats for friends",
        "kind": "pick_one",
        "is_path": False,
    },
    {
        "slug": "fair-sharing",
        "topic": "maths",
        "name": "Fair Sharing",
        "short_description": "Split snacks equally",
        "kind": "pick_one",
        "is_path": False,
    },
    {
        "slug": "balance-it",
        "topic": "maths",
        "name": "Balance It",
        "short_description": "Make both sides even",
        "kind": "pick_one",
        "is_path": False,
    },
    {
        "slug": "pips-shop",
        "topic": "maths",
        "name": "Pip's Shop",
        "short_description": "Pay with star tokens",
        "kind": "pick_one",
        "is_path": False,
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
        "slug": "guess",
        "topic": "reading-letters",
        "name": "Guess",
        "short_description": "Look at the picture and pick the word",
        "kind": "pick_one",
        "is_path": False,
    },
    {
        "slug": "spelling",
        "topic": "reading-letters",
        "name": "Spelling",
        "short_description": "Find the missing letter",
        "kind": "pick_one",
        "is_path": False,
    },
    {
        "slug": "trace",
        "topic": "reading-letters",
        "name": "Trace",
        "short_description": "Trace letters with Pip",
        "kind": "pick_one",
        "is_path": False,
    },
    {
        "slug": "first-words",
        "topic": "reading-letters",
        "name": "First Words",
        "short_description": "Tap the word you hear",
        "kind": "pick_one",
        "is_path": False,
    },
    {
        "slug": "rhyme-time",
        "topic": "reading-letters",
        "name": "Rhyme Time",
        "short_description": "Find the word that rhymes",
        "kind": "pick_one",
        "is_path": False,
    },
    {
        "slug": "big-small-letters",
        "topic": "reading-letters",
        "name": "Big and Small Letters",
        "short_description": "Match big and small letters",
        "kind": "pick_one",
        "is_path": False,
    },
    {
        "slug": "build-a-word",
        "topic": "reading-letters",
        "name": "Build a Word",
        "short_description": "Put the letters in order",
        "kind": "order",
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
        "slug": "smallest-to-biggest",
        "topic": "shapes-space",
        "name": "Smallest to Biggest",
        "short_description": "Put shapes in size order",
        "kind": "order",
        "is_path": False,
    },
    {
        "slug": "pips-maze",
        "topic": "shapes-space",
        "name": "Pip's Maze",
        "short_description": "Help Pip find the way",
        "kind": "pick_one",
        "is_path": False,
    },
    {
        "slug": "trace-numbers",
        "topic": "maths",
        "name": "Trace Numbers",
        "short_description": "Trace numbers 1 to 10 and count objects",
        "kind": "pick_one",
        "is_path": False,
    },
    {
        "slug": "trace-shapes",
        "topic": "shapes-space",
        "name": "Trace Shapes",
        "short_description": "Trace lines, patterns, and 6 shapes",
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
    {
        "slug": "float-or-sink",
        "topic": "thinking-creative",
        "name": "Float or Sink",
        "short_description": "Guess what happens in water",
        "kind": "pick_one",
        "is_path": False,
    },
    {
        "slug": "what-comes-next",
        "topic": "thinking-creative",
        "name": "What Comes Next",
        "short_description": "Finish the pattern",
        "kind": "pick_one",
        "is_path": False,
    },
    {
        "slug": "draw-with-pip",
        "topic": "thinking-creative",
        "name": "Draw with Pip",
        "short_description": "Trace a picture and add your own details",
        "kind": "pick_one",
        "is_path": False,
    },
    {
        "slug": "fruits",
        "topic": "picture-world",
        "name": "Fruits",
        "short_description": "Learn and find fruits",
        "kind": "look_learn",
        "is_path": False,
    },
    {
        "slug": "vegetables",
        "topic": "picture-world",
        "name": "Vegetables",
        "short_description": "Learn and find vegetables",
        "kind": "look_learn",
        "is_path": False,
    },
    {
        "slug": "animals",
        "topic": "picture-world",
        "name": "Animals",
        "short_description": "Learn and find animals",
        "kind": "look_learn",
        "is_path": False,
    },
    {
        "slug": "vehicles",
        "topic": "picture-world",
        "name": "Vehicles",
        "short_description": "Learn and find vehicles",
        "kind": "look_learn",
        "is_path": False,
    },
    {
        "slug": "colours",
        "topic": "picture-world",
        "name": "Colours",
        "short_description": "Learn and find colours",
        "kind": "look_learn",
        "is_path": False,
    },
    {
        "slug": "body-parts",
        "topic": "picture-world",
        "name": "Body Parts",
        "short_description": "Learn and find body parts",
        "kind": "look_learn",
        "is_path": False,
    },
    {
        "slug": "at-home",
        "topic": "picture-world",
        "name": "At Home",
        "short_description": "Learn and find things at home",
        "kind": "look_learn",
        "is_path": False,
    },
    {
        "slug": "letters-a-z",
        "topic": "picture-world",
        "name": "Letters A to Z",
        "short_description": "Learn and find letters",
        "kind": "look_learn",
        "is_path": False,
    },
    {
        "slug": "numbers",
        "topic": "picture-world",
        "name": "Numbers",
        "short_description": "Learn and find numbers",
        "kind": "look_learn",
        "is_path": False,
    },
]

COMING: Dict[str, List[str]] = {}

HIDDEN_SLUGS = {
    "dot-to-dot",
    "talk-with-pip",
    "first-letter",
    "pips-path",
    "where-is-pip",
    "garden-jigsaw",
    "shape-pictures",
    "pips-secret-code",
    "mix-the-paints",
    "colour-it",
    "story-time",
    "my-day-order",
    "get-dressed",
    "brush-teeth",
    "tidy-up",
    "pack-for-the-weather",
    "pips-clock",
    "feeling-faces",
    "how-does-friend-feel",
    "what-helps",
    "take-turns",
    "kind-choices",
    "who-needs-help",
}

HIDDEN: List[Dict[str, Any]] = [
    {"slug": "dot-to-dot", "topic": "maths", "kind": "pick_one"},
    {"slug": "talk-with-pip", "topic": "reading-letters", "kind": "pick_one"},
    {"slug": "first-letter", "topic": "reading-letters", "kind": "pick_one"},
    {"slug": "pips-path", "topic": "shapes-space", "kind": "order"},
    {"slug": "where-is-pip", "topic": "shapes-space", "kind": "pick_one"},
    {"slug": "garden-jigsaw", "topic": "shapes-space", "kind": "pick_one"},
    {"slug": "shape-pictures", "topic": "shapes-space", "kind": "pick_one"},
    {"slug": "pips-secret-code", "topic": "thinking-creative", "kind": "pick_one"},
    {"slug": "mix-the-paints", "topic": "thinking-creative", "kind": "pick_one"},
    {"slug": "colour-it", "topic": "thinking-creative", "kind": "pick_one"},
    {"slug": "story-time", "topic": "thinking-creative", "kind": "pick_one"},
    {"slug": "my-day-order", "topic": "everyday-skills", "kind": "order"},
    {"slug": "get-dressed", "topic": "everyday-skills", "kind": "order"},
    {"slug": "brush-teeth", "topic": "everyday-skills", "kind": "order"},
    {"slug": "tidy-up", "topic": "everyday-skills", "kind": "pick_one"},
    {"slug": "pack-for-the-weather", "topic": "everyday-skills", "kind": "pick_one"},
    {"slug": "pips-clock", "topic": "everyday-skills", "kind": "pick_one"},
    {"slug": "feeling-faces", "topic": "feelings-friends", "kind": "pick_one"},
    {"slug": "how-does-friend-feel", "topic": "feelings-friends", "kind": "pick_one"},
    {"slug": "what-helps", "topic": "feelings-friends", "kind": "pick_one"},
    {"slug": "take-turns", "topic": "feelings-friends", "kind": "pick_one"},
    {"slug": "kind-choices", "topic": "feelings-friends", "kind": "pick_one"},
    {"slug": "who-needs-help", "topic": "feelings-friends", "kind": "pick_one"},
]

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
        if item["slug"] in HIDDEN_SLUGS:
            continue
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
            "uses_lessons": item["slug"] in LESSON_GAMES,
            "is_path": item["is_path"],
        }
    for topic, slugs in COMING.items():
        kind = "look_learn" if topic == "picture-world" else "pick_one"
        for slug in slugs:
            if slug in live_slugs or slug in HIDDEN_SLUGS:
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
    for item in HIDDEN:
        slug = item["slug"]
        if slug not in HIDDEN_SLUGS:
            continue
        topic = item["topic"]
        order_in_topic[topic] = order_in_topic.get(topic, 0) + 1
        name = _title(slug)
        yield {
            "slug": slug,
            "topic_slug": topic,
            "name": name,
            "short_description": f"Hidden: {name}",
            "kind": item["kind"],
            "tile_url": f"/static/games/{slug}.png",
            "sort_order": order_in_topic[topic],
            "status": "hidden",
            "uses_lessons": slug in LESSON_GAMES,
            "is_path": False,
        }


def seed(db: Any) -> Dict[str, int]:
    for index, (slug, name) in enumerate(TOPICS, start=1):
        _upsert_topic(db, slug, name, index)
    for index, (slug, name) in enumerate(HIDDEN_TOPICS, start=len(TOPICS) + 1):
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
