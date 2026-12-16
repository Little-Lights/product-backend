"""Phase 7: Today, done marks, history, summaries, coins and cheers.
Every row is made in the test's own throwaway database. No real files leave tmp.
"""
import uuid
from collections.abc import Iterator
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Callable

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from tests.test_family import add_child, join, profile_id, sign_in

PARENT = "parent.a@example.com"
HELPER = "helper.b@example.com"
STRANGER = "stranger.x@example.com"
MON = date(2026, 12, 14)  # a Monday
ALL_DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


@pytest.fixture
def db_factory() -> Iterator[Any]:
    from db.models import Base

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    yield sessionmaker(bind=engine, autoflush=False)
    engine.dispose()


@pytest.fixture
def make(app: Any, db_factory: Any) -> Iterator[Callable[[], TestClient]]:
    from db.models import get_db

    def override() -> Iterator[Any]:
        db = db_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override
    try:
        yield lambda: TestClient(app)
    finally:
        app.dependency_overrides.clear()


@pytest.fixture
def codes(monkeypatch: pytest.MonkeyPatch) -> list:
    import routers.email_auth as email_auth

    sent: list = []

    def fake(to_email: str, code: str) -> bool:
        sent.append((to_email, code))
        return True

    monkeypatch.setattr(email_auth, "send_sign_in_code_email", fake)
    return sent


@pytest.fixture
def media(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    for sub in ("images", "audio", "videos"):
        (tmp_path / "media" / sub).mkdir(parents=True)
    return tmp_path


def uid() -> str:
    return str(uuid.uuid4())


def setup(make: Any, codes: list, db_factory: Any, coins: int = 2, bonus: int = 1) -> dict:
    parent = sign_in(make, codes, PARENT)
    child_id = add_child(db_factory, profile_id(parent))
    routine = parent.post("/api/routine", json={
        "child_id": child_id, "name": "Morning", "coins": coins, "bonus": bonus, "steps": [{"text": "Wake up"}],
    }).json()
    item = parent.post("/api/routine/day-items", json={
        "child_id": child_id, "kind": "ROUTINE", "title": "Morning", "routine_id": routine["id"], "days": ALL_DAYS,
        "time_local": "07:30", "timezone": "Asia/Kolkata",
    }).json()
    return {"parent": parent, "child_id": child_id, "routine": routine, "item": item}


def child_mode(client: TestClient, child_id: int) -> None:
    client.post("/api/auth/child-pin", json={"pin": "2468"})
    assert client.post("/api/auth/child-mode", json={"child_id": child_id}).status_code == 200


def leave(client: TestClient) -> None:
    assert client.post("/api/auth/child-mode/exit", json={"pin": "2468"}).status_code == 200


def ask(client: TestClient, s: dict, on: date = MON, help_choice: str = "SELF", rid: str = "") -> Any:
    return client.post("/api/coins/requests", json={
        "id": rid or uid(), "child_id": s["child_id"], "day_item_id": s["item"]["id"], "on_date": on.isoformat(),
        "help_choice": help_choice,
    })


def give_coins(s: dict, times: int) -> None:
    for offset in range(times):
        req = ask(s["parent"], s, MON + timedelta(days=offset)).json()["request"]
        s["parent"].post(f"/api/coins/requests/{req['id']}/decide", json={
            "child_id": s["child_id"], "decision": "APPROVED", "via": "PHONE"})


# ---------- today, week, marks ----------

def test_day_and_week(make: Any, codes: list, db_factory: Any) -> None:
    s = setup(make, codes, db_factory)
    parent, child_id = s["parent"], s["child_id"]
    visit = parent.post("/api/routine/day-items", json={
        "child_id": child_id, "kind": "APPOINTMENT", "title": "Dentist", "on_date": "2026-12-16",
        "time_local": "06:00", "timezone": "Asia/Kolkata"}).json()
    day = parent.get(f"/api/routine/children/{child_id}/day", params={"on": "2026-12-16"}).json()
    assert [i["id"] for i in day["items"]] == [visit["id"], s["item"]["id"]]
    assert day["up_next_id"] == visit["id"] and day["jar"]["coins"] == 0 and day["pending"] == []
    monday = parent.get(f"/api/routine/children/{child_id}/day", params={"on": MON.isoformat()}).json()
    assert [i["id"] for i in monday["items"]] == [s["item"]["id"]]
    assert parent.get(f"/api/routine/children/{child_id}/day", params={"tz": "Asia/Kolkata"}).status_code == 200
    assert parent.get(f"/api/routine/children/{child_id}/day", params={"tz": "Nope/Zone"}).json()["code"] == "bad_timezone"
    week = parent.get(f"/api/routine/children/{child_id}/week", params={"start": MON.isoformat()}).json()
    assert len(week["days"]) == 7 and week["empty"] is False
    assert [len(d["items"]) for d in week["days"]] == [1, 1, 2, 1, 1, 1, 1]
    parent.patch(f"/api/routine/day-items/{s['item']['id']}", json={"paused": True})
    paused = parent.get(f"/api/routine/children/{child_id}/day", params={"on": MON.isoformat()}).json()
    assert paused["items"] == [] and paused["up_next_id"] is None
    assert sign_in(make, codes, STRANGER).get(f"/api/routine/children/{child_id}/day").status_code == 404


def test_mark_done_change_and_undo(make: Any, codes: list, db_factory: Any) -> None:
    s = setup(make, codes, db_factory)
    parent, child_id, item = s["parent"], s["child_id"], s["item"]
    body = {"child_id": child_id, "day_item_id": item["id"], "on_date": MON.isoformat(), "state": "DONE", "help": "TOGETHER"}
    first = parent.post("/api/routine/occurrences", json=body)
    assert first.status_code == 201 and first.json()["routine_id"] == s["routine"]["id"]
    again = parent.post("/api/routine/occurrences", json={**body, "help": "HIMSELF", "note": "All by himself", "win": True})
    assert again.status_code == 200 and again.json()["id"] == first.json()["id"] and again.json()["help"] == "HIMSELF"
    day = parent.get(f"/api/routine/children/{child_id}/day", params={"on": MON.isoformat()}).json()
    assert len(day["occurrences"]) == 1 and day["up_next_id"] is None
    off_day = parent.post("/api/routine/day-items", json={
        "child_id": child_id, "kind": "REMINDER", "title": "Swim", "days": ["Fri"], "time_local": "17:00", "timezone": "UTC"}).json()
    wrong = parent.post("/api/routine/occurrences", json={**body, "day_item_id": off_day["id"]})
    assert wrong.json()["code"] == "not_on_this_day"
    assert parent.post("/api/routine/occurrences", json={**body, "child_id": 999}).status_code == 404
    assert parent.post("/api/routine/occurrences", json={**body, "state": "MISSED"}).status_code == 422
    assert sign_in(make, codes, STRANGER).post("/api/routine/occurrences", json=body).status_code == 404
    assert parent.delete(f"/api/routine/occurrences/{first.json()['id']}").status_code == 200
    assert parent.delete(f"/api/routine/occurrences/{first.json()['id']}").status_code == 404


def test_history_shows_marks_and_notes(make: Any, codes: list, db_factory: Any) -> None:
    s = setup(make, codes, db_factory)
    parent, child_id, item = s["parent"], s["child_id"], s["item"]
    for offset, state in ((0, "DONE"), (1, "SKIPPED")):
        parent.post("/api/routine/occurrences", json={
            "child_id": child_id, "day_item_id": item["id"], "on_date": (MON + timedelta(days=offset)).isoformat(), "state": state})
    parent.post("/api/notes", json={"child_id": child_id, "body": "Liked the song", "day_item_id": item["id"]})
    history = parent.get(f"/api/routine/day-items/{item['id']}/history").json()
    assert [o["state"] for o in history["occurrences"]] == ["SKIPPED", "DONE"]
    assert history["last_done"]["on_date"] == MON.isoformat()
    assert [n["body"] for n in history["notes"]] == ["Liked the song"]
    assert parent.get("/api/routine/day-items/999/history").status_code == 404


def test_summary_week_and_first_time_on_his_own(make: Any, codes: list, db_factory: Any) -> None:
    s = setup(make, codes, db_factory)
    parent, child_id, item = s["parent"], s["child_id"], s["item"]
    prev = MON - timedelta(days=7)
    parent.post("/api/routine/occurrences", json={
        "child_id": child_id, "day_item_id": item["id"], "on_date": prev.isoformat(), "state": "DONE", "help": "TOGETHER"})
    for offset, help_kind in ((0, "HIMSELF"), (1, "LITTLE_HELP"), (2, "HIMSELF")):
        parent.post("/api/routine/occurrences", json={
            "child_id": child_id, "day_item_id": item["id"], "on_date": (MON + timedelta(days=offset)).isoformat(),
            "state": "DONE", "help": help_kind, "win": offset == 2, "note": "Did it" if offset == 2 else None})
    parent.post("/api/notes", json={"child_id": child_id, "kind": "win", "body": "Said hello", "happened_on": "2026-12-15"})
    req = ask(parent, s, MON).json()["request"]
    parent.post(f"/api/coins/requests/{req['id']}/decide", json={"child_id": child_id, "decision": "APPROVED", "via": "PHONE"})
    week = parent.get(f"/api/routine/children/{child_id}/summary", params={"on": "2026-12-17"}).json()
    assert week["start"] == MON.isoformat() and week["end"] == "2026-12-20"
    assert week["totals"] == {"done": 3, "on_his_own": 2, "little_help": 1, "together": 0}
    assert week["more_on_his_own"] is True and week["coins_earned"] == 3
    routine = week["routines"][0]
    assert routine["times_done"] == 3 and routine["first_time_on_his_own"] is True
    assert routine["first_time_on_his_own_date"] == MON.isoformat()
    assert {m["text"] for m in week["moments"]} == {"Said hello", "Did it"}
    night = parent.get(f"/api/routine/children/{child_id}/summary", params={"range_kind": "day", "on": "2026-12-15"}).json()
    assert night["totals"]["done"] == 1 and night["routines"][0]["first_time_on_his_own"] is False
    later = parent.get(f"/api/routine/children/{child_id}/summary", params={"on": "2026-12-24"}).json()
    assert later["routines"][0]["first_time_on_his_own"] is False
    assert parent.get(f"/api/routine/children/{child_id}/summary", params={"range_kind": "year"}).json()["code"] == "bad_range"


# ---------- coins ----------

def test_coin_request_approve_once_and_jar(make: Any, codes: list, db_factory: Any) -> None:
    from db.models import Child

    s = setup(make, codes, db_factory)
    parent, child_id = s["parent"], s["child_id"]
    rid = uid()
    created = ask(parent, s, rid=rid)
    assert created.status_code == 201 and created.json()["request"]["status"] == "PENDING"
    assert created.json()["request"]["earns"] == 3  # 2 coins + 1 bonus for doing it himself
    replay = ask(parent, s, rid=rid)
    assert replay.status_code == 200 and replay.json()["request"]["id"] == rid
    assert ask(parent, s, help_choice="LITTLE", rid=rid).json()["code"] == "idempotency_conflict"
    waiting = parent.get(f"/api/coins/children/{child_id}/requests", params={"status_filter": "PENDING"}).json()
    assert waiting["pending_coins"] == 3 and len(waiting["requests"]) == 1
    day = parent.get(f"/api/routine/children/{child_id}/day", params={"on": MON.isoformat()}).json()
    assert [p["id"] for p in day["pending"]] == [rid]
    decide = {"child_id": child_id, "decision": "APPROVED", "via": "PHONE"}
    first = parent.post(f"/api/coins/requests/{rid}/decide", json=decide).json()
    assert first["request"]["status"] == "APPROVED" and first["jar"]["coins"] == 3
    again = parent.post(f"/api/coins/requests/{rid}/decide", json=decide).json()
    assert again["jar"]["coins"] == 3
    not_yet = parent.post(f"/api/coins/requests/{rid}/decide", json={**decide, "decision": "NOT_YET"}).json()
    assert not_yet["request"]["status"] == "APPROVED" and not_yet["jar"]["coins"] == 3
    jar = parent.get(f"/api/coins/children/{child_id}/jar").json()
    assert jar["coins"] == 3 and jar["auto_approve"] is False
    ledger = parent.get(f"/api/coins/children/{child_id}/ledger").json()["entries"]
    assert [(e["kind"], e["delta"]) for e in ledger] == [("EARN_ROUTINE", 3)]
    db = db_factory()
    child: Any = db.query(Child).filter(Child.id == child_id).first()
    assert child.points == 100  # main's game points are separate and untouched
    db.close()


def test_not_yet_takes_nothing_and_help_change(make: Any, codes: list, db_factory: Any) -> None:
    s = setup(make, codes, db_factory)
    parent, child_id = s["parent"], s["child_id"]
    req = ask(parent, s).json()["request"]
    later = parent.post(f"/api/coins/requests/{req['id']}/decide", json={
        "child_id": child_id, "decision": "NOT_YET", "via": "PHONE"}).json()
    assert later["request"]["status"] == "NOT_YET" and later["jar"]["coins"] == 0
    paid = parent.post(f"/api/coins/requests/{req['id']}/decide", json={
        "child_id": child_id, "decision": "APPROVED", "via": "PHONE", "help_choice": "TOGETHER"}).json()
    assert paid["jar"]["coins"] == 2  # no self bonus once the grown-up said it was together


def test_coin_permissions_and_errors(make: Any, codes: list, db_factory: Any) -> None:
    s = setup(make, codes, db_factory)
    parent, child_id = s["parent"], s["child_id"]
    helper, _ = join(make, codes, db_factory, parent, HELPER, role="GUARDIAN")
    stranger = sign_in(make, codes, STRANGER)
    req = ask(helper, s).json()["request"]  # a helper may ask for the child
    decide = {"child_id": child_id, "decision": "APPROVED", "via": "PHONE"}
    assert helper.post(f"/api/coins/requests/{req['id']}/decide", json=decide).status_code == 403
    assert stranger.post(f"/api/coins/requests/{req['id']}/decide", json=decide).status_code == 404
    assert parent.post(f"/api/coins/requests/{req['id']}/decide", json={**decide, "child_id": 999}).status_code == 404
    assert ask(stranger, s).status_code == 404
    assert helper.post("/api/coins/requests/approve-all", json={"child_id": child_id, "ids": [req["id"]]}).status_code == 403
    assert parent.post("/api/coins/requests/approve-all", json={"child_id": child_id, "ids": [uid()]}).status_code == 404
    bad = parent.post("/api/coins/requests", json={"id": "nope", "child_id": child_id, "routine_id": 1, "on_date": "2026-12-14", "help_choice": "SELF"})
    assert bad.status_code == 422
    free = parent.post("/api/routine", json={"child_id": child_id, "name": "Free", "steps": []}).json()
    no_coins = parent.post("/api/coins/requests", json={
        "id": uid(), "child_id": child_id, "routine_id": free["id"], "on_date": "2026-12-14", "help_choice": "SELF"})
    assert no_coins.json()["code"] == "no_coins"
    assert stranger.get(f"/api/coins/children/{child_id}/jar").status_code == 404
    assert helper.patch(f"/api/coins/children/{child_id}/prefs", json={"auto_approve": True}).status_code == 403


def test_approve_all_and_auto_approve(make: Any, codes: list, db_factory: Any) -> None:
    s = setup(make, codes, db_factory)
    parent, child_id = s["parent"], s["child_id"]
    ids = [ask(parent, s, MON + timedelta(days=n)).json()["request"]["id"] for n in range(3)]
    result = parent.post("/api/coins/requests/approve-all", json={"child_id": child_id, "ids": ids}).json()
    assert result["jar"]["coins"] == 9 and {r["status"] for r in result["requests"]} == {"APPROVED"}
    again = parent.post("/api/coins/requests/approve-all", json={"child_id": child_id, "ids": ids}).json()
    assert again["jar"]["coins"] == 9
    assert parent.patch(f"/api/coins/children/{child_id}/prefs", json={"auto_approve": True}).json()["auto_approve"] is True
    auto = ask(parent, s, MON + timedelta(days=5), help_choice="LITTLE").json()
    assert auto["request"]["status"] == "APPROVED" and auto["request"]["decided_via"] == "AUTO" and auto["jar"]["coins"] == 11


def test_shop_buy_once_and_wear(make: Any, codes: list, db_factory: Any) -> None:
    s = setup(make, codes, db_factory)
    parent, child_id = s["parent"], s["child_id"]
    assert len(parent.get("/api/coins/shop").json()["items"]) == 6
    buy = {"id": uid(), "child_id": child_id, "item_id": "s-star"}
    assert parent.post("/api/coins/shop/buy", json=buy).json()["code"] == "not_enough_coins"
    give_coins(s, 2)  # 6 coins
    bought = parent.post("/api/coins/shop/buy", json=buy).json()
    assert bought["jar"]["coins"] == 3 and [o["item_id"] for o in bought["owned"]] == ["s-star"]
    assert parent.post("/api/coins/shop/buy", json=buy).json()["jar"]["coins"] == 3  # resent: no second charge
    assert parent.post("/api/coins/shop/buy", json={**buy, "id": uid()}).json()["code"] == "already_owned"
    assert parent.post("/api/coins/shop/buy", json={**buy, "id": uid(), "item_id": "s-castle"}).json()["code"] == "unknown_item"
    assert parent.patch(f"/api/coins/children/{child_id}/prefs", json={"wear": "s-rug"}).json()["code"] == "item_not_owned"
    assert parent.patch(f"/api/coins/children/{child_id}/prefs", json={"wear": "s-star"}).json()["wear"] == "s-star"
    assert parent.get(f"/api/coins/children/{child_id}/items").json()["wear"] == "s-star"


def test_rewards_treats_and_goal(make: Any, codes: list, db_factory: Any) -> None:
    s = setup(make, codes, db_factory)
    parent, child_id = s["parent"], s["child_id"]
    helper, _ = join(make, codes, db_factory, parent, HELPER, role="GUARDIAN")
    body = {"child_id": child_id, "name": "Park with Dad", "pic": "park", "cost": 5, "giver_label": "Dad"}
    assert helper.post("/api/coins/rewards", json=body).status_code == 403
    reward = parent.post("/api/coins/rewards", json=body)
    assert reward.status_code == 201
    reward_id = reward.json()["id"]
    assert parent.patch(f"/api/coins/rewards/{reward_id}", json={"cost": 6}).json()["cost"] == 6
    assert parent.patch(f"/api/coins/rewards/{reward_id}", json={}).json()["code"] == "nothing_to_change"
    assert parent.patch(f"/api/coins/children/{child_id}/prefs", json={"goal_reward_id": reward_id}).json()["goal_reward_id"] == reward_id
    assert parent.get(f"/api/coins/children/{child_id}/jar").json()["goal"]["name"] == "Park with Dad"
    treat = {"id": uid(), "child_id": child_id, "reward_id": reward_id}
    assert parent.post("/api/coins/treats", json=treat).json()["code"] == "not_enough_coins"
    give_coins(s, 3)  # 9 coins
    asked = parent.post("/api/coins/treats", json=treat)
    assert asked.status_code == 201 and asked.json()["jar"]["coins"] == 3 and asked.json()["status"] == "ASKED"
    assert asked.json()["jar"]["goal_reward_id"] is None  # goal reached, so it is cleared
    assert parent.post("/api/coins/treats", json=treat).json()["jar"]["coins"] == 3
    listed = parent.get(f"/api/coins/children/{child_id}/treats", params={"status_filter": "ASKED"}).json()["treats"]
    assert [t["id"] for t in listed] == [treat["id"]] and listed[0]["reward"]["giver_label"] == "Dad"
    done = helper.post(f"/api/coins/treats/{treat['id']}/done").json()
    assert done["status"] == "DONE" and done["jar"]["coins"] == 3
    kept = parent.delete(f"/api/coins/rewards/{reward_id}").json()
    assert kept["kept_for_history"] is True and kept["active"] is False
    other = parent.post("/api/coins/rewards", json={**body, "name": "Bake"}).json()
    assert parent.delete(f"/api/coins/rewards/{other['id']}").json()["kept_for_history"] is False
    assert sign_in(make, codes, STRANGER).post(f"/api/coins/treats/{treat['id']}/done").status_code == 404


# ---------- child mode ----------

def test_child_mode_day_coins_and_refusals(make: Any, codes: list, db_factory: Any) -> None:
    s = setup(make, codes, db_factory)
    parent, child_id, item = s["parent"], s["child_id"], s["item"]
    sibling = add_child(db_factory, profile_id(parent), name="Leo")
    reward = parent.post("/api/coins/rewards", json={
        "child_id": child_id, "name": "Story", "pic": "book", "cost": 1, "giver_label": "Mum"}).json()
    parent.post("/api/cheers", data={"child_id": str(child_id), "text": "Well done!"})
    child_mode(parent, child_id)
    day = parent.get(f"/api/routine/children/{child_id}/day", params={"on": MON.isoformat()})
    assert day.status_code == 200 and day.json()["pending"] == []
    mark = {"child_id": child_id, "day_item_id": item["id"], "on_date": MON.isoformat(), "state": "DONE"}
    assert parent.post("/api/routine/occurrences", json=mark).status_code == 201
    assert parent.post("/api/routine/occurrences", json={**mark, "state": "SKIPPED"}).json()["code"] == "child_mode"
    req = ask(parent, s).json()["request"]
    assert req["status"] == "PENDING"
    phone = {"child_id": child_id, "decision": "APPROVED", "via": "PHONE"}
    assert parent.post(f"/api/coins/requests/{req['id']}/decide", json=phone).json()["code"] == "child_mode"
    hold = {**phone, "via": "TABLET_HOLD"}
    assert parent.post(f"/api/coins/requests/{req['id']}/decide", json={**hold, "help_choice": "SELF"}).json()["code"] == "child_mode"
    paid = parent.post(f"/api/coins/requests/{req['id']}/decide", json=hold).json()
    assert paid["jar"]["coins"] == 3
    for path in ("jar", "rewards", "treats", "items"):
        assert parent.get(f"/api/coins/children/{child_id}/{path}").status_code == 200
    assert parent.get("/api/coins/shop").status_code == 200
    assert parent.patch(f"/api/coins/children/{child_id}/prefs", json={"goal_reward_id": reward["id"]}).status_code == 200
    assert parent.patch(f"/api/coins/children/{child_id}/prefs", json={"auto_approve": True}).json()["code"] == "child_mode"
    assert parent.post("/api/coins/treats", json={"id": uid(), "child_id": child_id, "reward_id": reward["id"]}).status_code == 201
    assert parent.post("/api/coins/shop/buy", json={"id": uid(), "child_id": child_id, "item_id": "s-plant"}).status_code == 200
    cheers = parent.get(f"/api/cheers/children/{child_id}").json()["cheers"]
    assert parent.post(f"/api/cheers/{cheers[0]['id']}/seen", json={"child_id": child_id}).json()["seen_at"]
    refused = [
        parent.get(f"/api/routine/children/{sibling}/day"),
        parent.get(f"/api/routine/children/{child_id}/week"),
        parent.get(f"/api/routine/children/{child_id}/summary"),
        parent.get(f"/api/routine/day-items/{item['id']}/history"),
        parent.get(f"/api/coins/children/{child_id}/ledger"),
        parent.get(f"/api/coins/children/{child_id}/requests"),
        parent.post("/api/coins/requests/approve-all", json={"child_id": child_id, "ids": [req["id"]]}),
        parent.post("/api/coins/rewards", json={"child_id": child_id, "name": "x", "pic": "x", "cost": 1, "giver_label": "x"}),
        parent.post("/api/cheers", data={"child_id": str(child_id), "text": "x"}),
        parent.get(f"/api/coins/children/{sibling}/jar"),
        parent.post("/api/coins/requests", json={
            "id": uid(), "child_id": sibling, "routine_id": 1, "on_date": "2026-12-14", "help_choice": "SELF"}),
    ]
    for response in refused:
        assert response.status_code == 403 and response.json()["code"] == "child_mode"
    leave(parent)
    assert parent.get(f"/api/coins/children/{child_id}/ledger").status_code == 200


# ---------- cheers ----------

M4A = b"\x00\x00\x00\x20ftypM4A \x00\x00\x00\x00" + b"\x00" * 64
MP4 = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00" + b"\x00" * 64


def test_cheers_text_voice_video_and_rules(make: Any, codes: list, db_factory: Any, media: Path) -> None:
    s = setup(make, codes, db_factory)
    parent, child_id = s["parent"], s["child_id"]
    helper, _ = join(make, codes, db_factory, parent, HELPER, role="GUARDIAN")
    words = helper.post("/api/cheers", data={"child_id": str(child_id), "text": "  Proud of you  "})
    assert words.status_code == 201 and words.json()["text"] == "Proud of you" and words.json()["from"]["name"] == "Helper"
    voice = parent.post("/api/cheers", data={"child_id": str(child_id)}, files={"media_file": ("v.m4a", M4A, "audio/mp4")})
    assert voice.status_code == 201 and voice.json()["media_kind"] == "audio" and voice.json()["media_url"].startswith("media/audio/")
    video = parent.post("/api/cheers", data={"child_id": str(child_id), "text": "Look!"}, files={"media_file": ("c.mp4", MP4, "video/mp4")})
    assert video.json()["media_kind"] == "video"
    assert len(list((media / "media" / "audio").iterdir())) == 1
    fake = parent.post("/api/cheers", data={"child_id": str(child_id)}, files={"media_file": ("x.mp3", b"not audio at all", "audio/mpeg")})
    assert fake.status_code == 415 and fake.json()["code"] == "media_type_not_allowed"
    assert parent.post("/api/cheers", data={"child_id": str(child_id)}).json()["code"] == "cheer_empty"
    assert parent.post("/api/cheers", data={"child_id": str(child_id), "text": "x" * 301}).json()["code"] == "text_too_long"
    listed = parent.get(f"/api/cheers/children/{child_id}").json()["cheers"]
    assert [c["id"] for c in listed] == [video.json()["id"], voice.json()["id"], words.json()["id"]]
    parent.post(f"/api/cheers/{words.json()['id']}/seen", json={"child_id": child_id})
    assert len(parent.get(f"/api/cheers/children/{child_id}", params={"unseen": True}).json()["cheers"]) == 2
    assert helper.delete(f"/api/cheers/{voice.json()['id']}").status_code == 403
    assert parent.delete(f"/api/cheers/{voice.json()['id']}").status_code == 200
    assert list((media / "media" / "audio").iterdir()) == []
    assert helper.delete(f"/api/cheers/{words.json()['id']}").status_code == 200
    stranger = sign_in(make, codes, STRANGER)
    assert stranger.post("/api/cheers", data={"child_id": str(child_id), "text": "hi"}).status_code == 404
    assert stranger.get(f"/api/cheers/children/{child_id}").status_code == 404
    assert stranger.delete(f"/api/cheers/{video.json()['id']}").status_code == 404
