from datetime import date, datetime, timedelta, timezone
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from db.models import (
    AnswerEvent,
    Category,
    Child,
    ChildGameProgress,
    ChildModePin,
    CoinLedger,
    CoinPrefs,
    LearnGame,
    LearnGameStop,
    LearnSettings,
    PlaySession,
    Profile,
    SessionLocal,
    Skill,
    User,
    VerificationOTP,
)
from main import app
from routers.email_auth import _hash_code
from scripts.seed_learn_games import seed
from utils.coins import grant
from utils.stars import local_today, stamp_local_date
from db.models import CoinRequest


PASSWORD = "test-password-1"


@pytest.fixture(scope="session")
def client():
    db = SessionLocal()
    try:
        seed(db)
        seed(db)
    finally:
        db.close()
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def _user(db, email: str) -> User:
    user = User(email=email, is_verified=True, is_active=True)
    user.set_password(PASSWORD)
    db.add(user)
    db.flush()
    db.add(Profile(user_id=user.id, name=email.split("@")[0]))
    db.commit()
    db.refresh(user)
    return user


def _child(db, user: User, name: str = "Pip") -> Child:
    child = Child(profile_id=user.profile.id, name=name)
    db.add(child)
    db.commit()
    db.refresh(child)
    return child


def _login(client: TestClient, email: str) -> None:
    response = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200


def _family(db, client, suffix: str):
    email = f"parent-{suffix}-{uuid4().hex[:8]}@example.com"
    user = _user(db, email)
    child = _child(db, user)
    _login(client, email)
    return user, child


def _event(correct=True, hint=False, event_id=None, stop=1, level=1):
    return {
        "client_event_id": event_id or str(uuid4()),
        "question_key": "q1",
        "stop_index": stop,
        "level": level,
        "correct": correct,
        "used_hint": hint,
        "answered_at": datetime.now(timezone.utc).isoformat(),
    }


def _start(client, child_id, slug="count-with-pip"):
    response = client.post("/api/play-sessions", json={
        "child_id": child_id,
        "game_slug": slug,
        "mode": "together",
        "planned_minutes": 15,
        "tz": "Asia/Kolkata",
    })
    assert response.status_code == 201, response.text
    return response.json()["session_id"]


def test_seed_twice_no_duplicates(db, client):
    first = seed(db)
    second = seed(db)
    assert first == second
    assert first["topics"] == 7
    assert first["games"] > 7
    live = db.query(LearnGame).filter(LearnGame.status == "live").count()
    assert live == 35


def test_reseed_updates_existing_game_status(db, client):
    row = db.query(LearnGame).filter(LearnGame.slug == "fruits").first()
    row.status = "coming_soon"
    db.commit()
    seed(db)
    db.expire_all()
    updated = db.query(LearnGame).filter(LearnGame.slug == "fruits").first()
    assert updated.status == "live"
    maths = db.query(LearnGame).filter(LearnGame.slug == "bigger-number").first()
    assert maths.status == "live"
    _ = client


def test_catalog_without_child(client, db):
    user, _child_row = _family(db, client, "catalog")
    response = client.get("/api/games/catalog")
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"stars_today", "topics"}
    assert body["stars_today"] == {"earned": 0, "cap": 300, "balance": 0}
    maths = next(topic for topic in body["topics"] if topic["slug"] == "maths")
    game = next(item for item in maths["games"] if item["slug"] == "count-with-pip")
    assert set(game) == {
        "slug", "name", "short_description", "kind", "tile_url", "status",
        "uses_lessons", "is_path", "child_state", "progress_label",
    }
    assert game["child_state"] == "new"
    assert all(item["status"] == "live" for item in maths["games"])
    pictures = next(topic for topic in body["topics"] if topic["slug"] == "picture-world")
    assert all(item["status"] == "live" for item in pictures["games"])
    live = [item for topic in body["topics"] if topic["slug"] != "authored-games" for item in topic["games"] if item["status"] == "live"]
    assert len(live) == 35
    authored = next(topic for topic in body["topics"] if topic["slug"] == "authored-games")
    assert authored["name"] == "Authored Games"
    reading = next(topic for topic in body["topics"] if topic["slug"] == "reading-letters")
    assert all(item["status"] == "live" for item in reading["games"])
    guess = next(item for item in reading["games"] if item["slug"] == "guess")
    assert guess["uses_lessons"] is True
    _ = user


def test_count_path_guided_levels(client, db):
    _, child = _family(db, client, "path-rounds")
    session_id = _start(client, child.id)
    path = f"/api/play-sessions/{session_id}/events"
    for level in (1, 2, 3):
        rows = [dict(_event(level=level), round_step=step) for step in range(1, 5)]
        rows.append(dict(_event(level=level, correct=False), round_step=5))
        result = client.post(path, json={"events": rows}).json()
        assert result["progress"]["current_level"] == level
        assert result["stars_awarded"] == 4
        last = dict(_event(level=level), round_step=5)
        result = client.post(path, json={"events": [last]}).json()
        assert result["stars_awarded"] == 6
        assert result["progress"]["current_level"] == (level % 3) + 1
    assert result["stop_opened"] == 2
    assert result["progress"]["completed_stops"] == [1]


def test_guided_round_only_advances_on_completed_boards(client, db):
    _, child = _family(db, client, "guided")
    for slug, size in [("draw-with-pip", 3), ("trace-numbers", 4), ("memory-garden", 1), ("guess", 5)]:
        session_id = _start(client, child.id, slug)
        path = f"/api/play-sessions/{session_id}/events"
        misses = [dict(_event(correct=False), round_step=1) for _ in range(5)]
        result = client.post(path, json={"events": misses}).json()
        assert result["stars_awarded"] == 0
        assert result["progress"]["current_level"] == 1
        for step in range(1, size + 1):
            result = client.post(path, json={"events": [dict(_event(), round_step=step)]}).json()
            assert result["progress"]["current_level"] == (2 if step == size else 1)
            assert result["stars_awarded"] == (6 if step == size else 1)


def test_star_awards_write_ledger_and_jar(client, db):
    _user_row, child = _family(db, client, "stars")
    session_id = _start(client, child.id)
    events = [_event(correct=True) for _ in range(5)]
    response = client.post(f"/api/play-sessions/{session_id}/events", json={"events": events})
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"stars_awarded", "stars_today", "progress", "level_changed", "stop_opened"}
    assert body["stars_awarded"] == 10
    assert body["stars_today"]["earned"] == 10
    assert body["stars_today"]["balance"] == 10
    db.expire_all()
    prefs = db.query(CoinPrefs).filter(CoinPrefs.child_id == child.id).first()
    assert prefs.coins == 10
    kinds = {row.kind for row in db.query(CoinLedger).filter(CoinLedger.child_id == child.id).all()}
    assert "EARN_LEARN_GAME" in kinds
    assert "EARN_LEARN_ROUND" in kinds
    jar = client.get(f"/api/coins/children/{child.id}/jar")
    assert jar.status_code == 200
    assert jar.json()["coins"] == 10
    buy = client.post("/api/coins/shop/buy", json={
        "id": str(uuid4()),
        "child_id": child.id,
        "item_id": "s-star",
    })
    assert buy.status_code == 200, buy.text
    assert buy.json()["jar"]["coins"] == 7


def test_treat_spend_after_game_stars(client, db):
    user, child = _family(db, client, "treat")
    session_id = _start(client, child.id)
    client.post(f"/api/play-sessions/{session_id}/events", json={"events": [_event() for _ in range(3)]})
    reward = client.post("/api/coins/rewards", json={
        "child_id": child.id,
        "name": "Park",
        "pic": "park",
        "cost": 2,
        "giver_label": "Mum",
    })
    assert reward.status_code == 201, reward.text
    treat = client.post("/api/coins/treats", json={
        "id": str(uuid4()),
        "child_id": child.id,
        "reward_id": reward.json()["id"],
    })
    assert treat.status_code == 201, treat.text
    _ = user


def test_daily_cap_partial_zero_and_new_day(client, db):
    _user_row, child = _family(db, client, "cap")
    session_id = _start(client, child.id)
    session = db.query(PlaySession).filter(PlaySession.id == session_id).first()
    session.round_progress = 4
    db.add(AnswerEvent(
        session_id=session_id,
        child_id=child.id,
        client_event_id=str(uuid4()),
        question_key="seed",
        stop_index=1,
        level=1,
        correct=False,
        used_hint=False,
        answered_at=datetime.now(timezone.utc).replace(tzinfo=None),
        stars=298,
        local_date=local_today("Asia/Kolkata"),
    ))
    prefs = db.query(CoinPrefs).filter(CoinPrefs.child_id == child.id).first()
    if prefs is None:
        prefs = CoinPrefs(child_id=child.id, coins=298, auto_approve=False)
        db.add(prefs)
    else:
        prefs.coins = 298
    db.commit()
    response = client.post(
        f"/api/play-sessions/{session_id}/events",
        json={"events": [_event(correct=False)]},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["stars_awarded"] == 2
    assert body["stars_today"]["earned"] == 300
    zero = client.post(
        f"/api/play-sessions/{session_id}/events",
        json={"events": [_event(correct=True)]},
    )
    assert zero.status_code == 200
    assert zero.json()["stars_awarded"] == 0
    db.expire_all()
    saved = db.query(AnswerEvent).filter(AnswerEvent.session_id == session_id, AnswerEvent.question_key == "q1").count()
    assert saved == 2
    for row in db.query(AnswerEvent).filter(AnswerEvent.child_id == child.id).all():
        row.local_date = local_today("Asia/Kolkata") - timedelta(days=1)
    db.commit()
    today = client.get(f"/api/children/{child.id}/stars/today")
    assert today.json()["earned"] == 0
    fresh = client.post(
        f"/api/play-sessions/{session_id}/events",
        json={"events": [_event(correct=True)]},
    )
    assert fresh.json()["stars_awarded"] == 1


def test_routine_and_spend_do_not_count_toward_cap(client, db):
    user, child = _family(db, client, "routine")
    request = CoinRequest(
        id=str(uuid4()),
        child_id=child.id,
        routine_id=None,
        day_item_id=None,
        on_date=date.today(),
        help_choice="SELF",
        coins=4,
        bonus=0,
        status="PENDING",
    )
    db.add(request)
    db.commit()
    grant(db, request, user.id, "PHONE")
    db.commit()
    session_id = _start(client, child.id)
    play = client.post(f"/api/play-sessions/{session_id}/events", json={"events": [_event()]})
    assert play.json()["stars_today"]["earned"] == 1
    assert play.json()["stars_today"]["balance"] == 5
    buy = client.post("/api/coins/shop/buy", json={
        "id": str(uuid4()),
        "child_id": child.id,
        "item_id": "s-rainhat",
    })
    assert buy.status_code == 200, buy.text
    today = client.get(f"/api/children/{child.id}/stars/today")
    assert today.json()["earned"] == 1
    assert today.json()["balance"] == 3


def test_adaptive_up_down_and_open_stop(client, db):
    _user_row, child = _family(db, client, "adapt")
    session_id = _start(client, child.id)
    up = client.post(
        f"/api/play-sessions/{session_id}/events",
        json={"events": [_event(correct=True) for _ in range(3)]},
    )
    assert up.json()["level_changed"] == "up"
    assert up.json()["progress"]["current_level"] == 2
    down = client.post(
        f"/api/play-sessions/{session_id}/events",
        json={"events": [_event(correct=False), _event(correct=False)]},
    )
    assert down.json()["level_changed"] == "down"
    assert down.json()["progress"]["current_level"] == 1
    opened = None
    stop = 1
    level = 1
    for _ in range(3):
        for _n in range(3):
            response = client.post(
                f"/api/play-sessions/{session_id}/events",
                json={"events": [_event(correct=True, stop=stop, level=level)]},
            )
            opened = response.json()
            stop = opened["progress"]["current_stop"]
            level = opened["progress"]["current_level"]
    assert opened is not None
    assert opened["progress"]["current_stop"] == 2
    assert 1 in opened["progress"]["completed_stops"]
    path = client.get(f"/api/children/{child.id}/games/count-with-pip/path")
    assert path.status_code == 200
    body = path.json()
    assert set(body) == {"game_name", "total_stops", "done_count", "stops", "current"}
    assert body["total_stops"] == 11
    assert body["done_count"] == 1


def test_idempotent_events_and_conflict(client, db):
    _user_row, child = _family(db, client, "idem")
    session_id = _start(client, child.id)
    event_id = str(uuid4())
    payload = {"events": [_event(event_id=event_id), _event(event_id=event_id)]}
    first = client.post(f"/api/play-sessions/{session_id}/events", json=payload)
    assert first.json()["stars_awarded"] == 1
    second = client.post(f"/api/play-sessions/{session_id}/events", json={"events": [_event(event_id=event_id)]})
    assert second.json()["stars_awarded"] == 0
    db.expire_all()
    prefs = db.query(CoinPrefs).filter(CoinPrefs.child_id == child.id).first()
    assert prefs.coins == 1
    other = _start(client, child.id, slug="letter-sounds")
    conflict = client.post(f"/api/play-sessions/{other}/events", json={"events": [_event(event_id=event_id)]})
    assert conflict.status_code == 409
    assert conflict.json()["code"] == "idempotency_conflict"


def test_event_failure_rolls_back(client, db, monkeypatch):
    _user_row, child = _family(db, client, "roll")
    session_id = _start(client, child.id)

    def boom(*_args, **_kwargs):
        raise RuntimeError("ledger failed")

    monkeypatch.setattr("routers.play_sessions.grant_learn_game", boom)
    with pytest.raises(RuntimeError):
        client.post(f"/api/play-sessions/{session_id}/events", json={"events": [_event()]})
    db.expire_all()
    assert db.query(AnswerEvent).filter(AnswerEvent.session_id == session_id).count() == 0
    prefs = db.query(CoinPrefs).filter(CoinPrefs.child_id == child.id).first()
    assert prefs is None or prefs.coins == 0


def test_balance_on_read_endpoints_and_end_twice(client, db):
    _user_row, child = _family(db, client, "bal")
    session_id = _start(client, child.id)
    events = client.post(f"/api/play-sessions/{session_id}/events", json={"events": [_event(), _event()]})
    catalog = client.get(f"/api/games/catalog?child_id={child.id}")
    today = client.get(f"/api/children/{child.id}/stars/today")
    end = client.post(f"/api/play-sessions/{session_id}/end", json={
        "end_reason": "unlocked",
        "ended_at": datetime.now(timezone.utc).isoformat(),
    })
    again = client.post(f"/api/play-sessions/{session_id}/end", json={
        "end_reason": "completed",
        "ended_at": datetime.now(timezone.utc).isoformat(),
    })
    assert catalog.json()["stars_today"]["balance"] == 2
    assert events.json()["stars_today"]["balance"] == 2
    assert today.json()["balance"] == 2
    assert end.json()["balance"] == 2
    assert again.json()["stars_earned"] == end.json()["stars_earned"] == 2
    ended = client.post(f"/api/play-sessions/{session_id}/events", json={"events": [_event()]})
    assert ended.status_code == 409
    assert ended.json()["code"] == "session_ended"
    db.expire_all()
    prefs = db.query(CoinPrefs).filter(CoinPrefs.child_id == child.id).first()
    assert prefs.coins == 2


def test_existing_coin_and_routine_shapes(client, db):
    _user_row, child = _family(db, client, "exist")
    jar = client.get(f"/api/coins/children/{child.id}/jar")
    assert jar.status_code == 200
    assert set(jar.json()) >= {"child_id", "coins", "goal_reward_id", "auto_approve", "wear", "goal"}
    ledger = client.get(f"/api/coins/children/{child.id}/ledger")
    assert ledger.status_code == 200
    assert set(ledger.json()) == {"child_id", "entries"}
    shop = client.get("/api/coins/shop")
    assert shop.status_code == 200
    assert "items" in shop.json()


def test_other_family_child_is_404(client, db):
    _user_a, child_a = _family(db, client, "own")
    email_b = f"other-{uuid4().hex[:8]}@example.com"
    user_b = _user(db, email_b)
    child_b = _child(db, user_b, "Other")
    _login(client, email_b)
    denied = client.get(f"/api/games/catalog?child_id={child_a.id}")
    assert denied.status_code == 404
    path = client.get(f"/api/children/{child_a.id}/games/count-with-pip/path")
    assert path.status_code == 404
    _ = child_b


def test_learn_settings_and_game_detail(client, db):
    _user_row, child = _family(db, client, "set")
    settings = client.get("/api/me/learn-settings")
    assert settings.json() == {"default_play_minutes": 15}
    bad = client.patch("/api/me/learn-settings", json={"default_play_minutes": 12})
    assert bad.status_code == 422
    ok = client.patch("/api/me/learn-settings", json={"default_play_minutes": 25})
    assert ok.json() == {"default_play_minutes": 25}
    detail = client.get(f"/api/games/count-with-pip?child_id={child.id}")
    assert detail.status_code == 200
    body = detail.json()
    assert set(body) == {"game", "stops", "packs", "progress"}
    assert body["packs"] == []
    assert len(body["stops"]) == 11
    missing = client.get("/api/games/does-not-exist")
    assert missing.status_code == 404
    assert missing.json()["code"] == "game_not_found"


def test_lesson_session(client, db):
    _user_row, child = _family(db, client, "lesson")
    category = Category(name=f"Cat {uuid4().hex[:6]}", description="d")
    db.add(category)
    db.flush()
    skill = Skill(category_id=category.id, title=f"Lesson {uuid4().hex[:6]}", overview="o")
    db.add(skill)
    db.commit()
    start = client.post("/api/play-sessions", json={
        "child_id": child.id,
        "lesson_id": skill.id,
        "mode": "together",
        "planned_minutes": None,
    })
    assert start.status_code == 201, start.text
    session_id = start.json()["session_id"]
    events = client.post(f"/api/play-sessions/{session_id}/events", json={"events": [_event()]})
    assert events.json()["progress"] == {"current_stop": 0, "current_level": 0, "completed_stops": []}
    end = client.post(f"/api/play-sessions/{session_id}/end", json={
        "end_reason": "completed",
        "ended_at": datetime.now(timezone.utc).isoformat(),
    })
    assert end.json()["game_name"] == skill.title
    assert end.json()["start_stop"] is None


def _capture_email(monkeypatch):
    sent = {}

    def fake(email, code):
        sent["email"] = email
        sent["code"] = code
        return True

    monkeypatch.setattr("routers.grown_up_reset.send_pin_reset_code_email", fake)
    return sent


def test_grown_up_reset_flow(client, db, monkeypatch):
    user, _child_row = _family(db, client, "reset")
    sent = _capture_email(monkeypatch)
    signed_out = TestClient(app)
    assert signed_out.post("/api/auth/grown-up-reset/send", json={}).status_code == 401
    send = client.post("/api/auth/grown-up-reset/send", json={})
    assert send.status_code == 200
    assert send.json() == {"sent": True}
    assert sent["email"] == user.email
    assert len(sent["code"]) == 6
    too_soon = client.post("/api/auth/grown-up-reset/send", json={})
    assert too_soon.status_code == 429
    assert too_soon.json()["code"] == "resend_too_soon"
    wrong = client.post("/api/auth/grown-up-reset/verify", json={"code": "000000"})
    assert wrong.status_code == 200
    assert wrong.json() == {"ok": False}
    bad_len = client.post("/api/auth/grown-up-reset/verify", json={"code": "12"})
    assert bad_len.json() == {"ok": False}
    missing = client.post("/api/auth/grown-up-reset/verify", json={})
    assert missing.status_code == 422
    not_string = client.post("/api/auth/grown-up-reset/verify", json={"code": 48213})
    assert not_string.status_code == 422
    ok = client.post("/api/auth/grown-up-reset/verify", json={"code": sent["code"]})
    assert ok.json() == {"ok": True}
    reused = client.post("/api/auth/grown-up-reset/verify", json={"code": sent["code"]})
    assert reused.json() == {"ok": False}
    pins = db.query(ChildModePin).count()
    assert pins == 0


def test_grown_up_reset_five_wrong_and_email_fail(client, db, monkeypatch):
    _user_row, _child_row = _family(db, client, "tries")
    sent = _capture_email(monkeypatch)
    client.post("/api/auth/grown-up-reset/send", json={})
    last = None
    for _ in range(5):
        last = client.post("/api/auth/grown-up-reset/verify", json={"code": "111111"})
    assert last is not None
    assert last.status_code == 429
    assert last.json()["code"] == "too_many_attempts"
    row = db.query(VerificationOTP).filter(VerificationOTP.purpose == "grown_up_reset").order_by(VerificationOTP.id.desc()).first()
    row.created_at = datetime.now() - timedelta(seconds=61)
    db.commit()

    def fail(_email, _code):
        return False

    monkeypatch.setattr("routers.grown_up_reset.send_pin_reset_code_email", fail)
    failed = client.post("/api/auth/grown-up-reset/send", json={})
    assert failed.status_code == 503
    assert failed.json()["code"] == "email_failed"
    _ = sent


def test_grown_up_codes_are_purpose_isolated(client, db, monkeypatch):
    user, _child_row = _family(db, client, "iso")
    sent = _capture_email(monkeypatch)
    now = datetime.now()
    db.add(VerificationOTP(
        email=user.email,
        otp="signinxxxx",
        is_used=True,
        purpose="sign_in",
        code_hash=_hash_code(user.email, "123456"),
        attempts=0,
        created_at=now,
        expires_at=now + timedelta(minutes=10),
    ))
    db.add(VerificationOTP(
        email=user.email,
        otp="pinresetxx",
        is_used=True,
        purpose="child_pin_reset",
        code_hash=_hash_code(user.email, "654321"),
        attempts=0,
        created_at=now,
        expires_at=now + timedelta(minutes=10),
    ))
    db.commit()
    client.post("/api/auth/grown-up-reset/send", json={})
    assert client.post("/api/auth/grown-up-reset/verify", json={"code": "123456"}).json() == {"ok": False}
    assert client.post("/api/auth/grown-up-reset/verify", json={"code": "654321"}).json() == {"ok": False}
    sign_in = client.post("/api/auth/email/verify", json={"email": user.email, "code": sent["code"]})
    assert sign_in.status_code != 200 or sign_in.json().get("message") != "Signed in"
    pin = client.post("/api/auth/child-pin/forgot/verify", json={"code": sent["code"]})
    assert pin.status_code != 200 or pin.json().get("detail") != "Code is right"


def test_expired_grown_up_code(client, db, monkeypatch):
    user, _child_row = _family(db, client, "exp")
    sent = _capture_email(monkeypatch)
    client.post("/api/auth/grown-up-reset/send", json={})
    row = (
        db.query(VerificationOTP)
        .filter(VerificationOTP.email == user.email, VerificationOTP.purpose == "grown_up_reset")
        .first()
    )
    row.expires_at = datetime.now() - timedelta(minutes=1)
    db.commit()
    expired = client.post("/api/auth/grown-up-reset/verify", json={"code": sent["code"]})
    assert expired.json() == {"ok": False}


def test_send_and_verify_rate_limits(client, db, monkeypatch):
    user, _child_row = _family(db, client, "limit")
    _capture_email(monkeypatch)
    for index in range(5):
        response = client.post("/api/auth/grown-up-reset/send", json={})
        assert response.status_code == 200, response.text
        row = (
            db.query(VerificationOTP)
            .filter(VerificationOTP.email == user.email, VerificationOTP.purpose == "grown_up_reset")
            .order_by(VerificationOTP.id.desc())
            .first()
        )
        row.created_at = datetime.now() - timedelta(seconds=61)
        db.commit()
        _ = index
    limited = client.post("/api/auth/grown-up-reset/send", json={})
    assert limited.status_code == 429
    assert limited.json()["code"] == "rate_limited"
    for _ in range(10):
        client.post("/api/auth/grown-up-reset/verify", json={"code": "000000"})
    verify_limited = client.post("/api/auth/grown-up-reset/verify", json={"code": "000000"})
    assert verify_limited.status_code == 429
    assert verify_limited.json()["code"] == "rate_limited"
    _ = LearnSettings


def test_local_today_defaults_to_kolkata(monkeypatch):
    frozen = datetime(2026, 12, 30, 20, 0, tzinfo=timezone.utc)

    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            if tz is None:
                return frozen.replace(tzinfo=None)
            return frozen.astimezone(tz)

    monkeypatch.setattr("utils.stars.datetime", FrozenDateTime)
    assert local_today(None) == date(2026, 12, 31)
    assert local_today("") == date(2026, 12, 31)
    assert local_today("Asia/Kolkata") == date(2026, 12, 31)
    assert stamp_local_date(datetime(2026, 12, 29, 20, 0), "Asia/Kolkata") == date(2026, 12, 30)
    assert stamp_local_date(datetime(2026, 12, 29, 20, 0, tzinfo=timezone.utc), None) == date(2026, 12, 30)


def test_stars_today_without_tz_uses_kolkata(client, db):
    _user_row, child = _family(db, client, "tzfallback")
    settings = db.query(LearnSettings).filter(LearnSettings.user_id == _user_row.id).first()
    if settings is not None:
        settings.timezone = None
        db.commit()
    today = client.get(f"/api/children/{child.id}/stars/today")
    assert today.status_code == 200
    start = client.post("/api/play-sessions", json={
        "child_id": child.id,
        "game_slug": "count-with-pip",
        "mode": "together",
        "planned_minutes": 15,
    })
    assert start.status_code == 201, start.text
    session_id = start.json()["session_id"]
    answered = datetime(2026, 12, 29, 20, 0, tzinfo=timezone.utc)
    event = _event()
    event["answered_at"] = answered.isoformat()
    response = client.post(f"/api/play-sessions/{session_id}/events", json={"events": [event]})
    assert response.status_code == 200, response.text
    db.expire_all()
    row = db.query(AnswerEvent).filter(AnswerEvent.session_id == session_id).first()
    assert row.local_date == date(2026, 12, 30)
    assert row.local_date == stamp_local_date(answered, "Asia/Kolkata")


def test_event_local_date_uses_answered_at_not_batch_arrival(client, db):
    _user_row, child = _family(db, client, "localdate")
    session_id = _start(client, child.id)
    yesterday = datetime.now(ZoneInfo("Asia/Kolkata")) - timedelta(days=1)
    event = _event()
    event["answered_at"] = yesterday.isoformat()
    response = client.post(f"/api/play-sessions/{session_id}/events", json={"events": [event]})
    assert response.status_code == 200, response.text
    assert response.json()["stars_awarded"] == 1
    assert response.json()["stars_today"]["earned"] == 0
    db.expire_all()
    row = db.query(AnswerEvent).filter(AnswerEvent.session_id == session_id).first()
    assert row.local_date == yesterday.date()
    today = client.get(f"/api/children/{child.id}/stars/today?tz=Asia/Kolkata")
    assert today.json()["earned"] == 0


def test_minutes_played_converts_ended_at_timezone(client, db):
    _user_row, child = _family(db, client, "minutes")
    start = client.post("/api/play-sessions", json={
        "child_id": child.id,
        "game_slug": "count-with-pip",
        "mode": "together",
        "planned_minutes": 15,
        "tz": "Asia/Kolkata",
    })
    assert start.status_code == 201, start.text
    session_id = start.json()["session_id"]
    started = datetime.fromisoformat(start.json()["started_at"])
    if started.tzinfo is None:
        started = started.replace(tzinfo=timezone.utc)
    ended = (started + timedelta(minutes=12)).astimezone(ZoneInfo("Asia/Kolkata"))
    response = client.post(f"/api/play-sessions/{session_id}/end", json={
        "end_reason": "completed",
        "ended_at": ended.isoformat(),
    })
    assert response.status_code == 200, response.text
    assert response.json()["minutes_played"] == 12
    naive_start = client.post("/api/play-sessions", json={
        "child_id": child.id,
        "game_slug": "letter-sounds",
        "mode": "together",
        "planned_minutes": 15,
        "tz": "Asia/Kolkata",
    })
    assert naive_start.status_code == 201, naive_start.text
    naive_started = datetime.fromisoformat(naive_start.json()["started_at"])
    naive_end = client.post(f"/api/play-sessions/{naive_start.json()['session_id']}/end", json={
        "end_reason": "unlocked",
        "ended_at": (naive_started + timedelta(minutes=7)).isoformat(),
    })
    assert naive_end.status_code == 200, naive_end.text
    assert naive_end.json()["minutes_played"] == 7


def test_seed_count_show_progression_and_rule_updates(db, client):
    stops = (
        db.query(LearnGameStop)
        .filter(LearnGameStop.game_slug == "count-with-pip")
        .order_by(LearnGameStop.stop_index)
        .all()
    )
    assert len(stops) == 11
    for stop in stops:
        assert stop.rules["show"] == ["apples", "dots", "numbers"]
    first = stops[0]
    first.rules = {"op": "count", "max": 5, "show": "apples"}
    db.commit()
    seed(db)
    db.expire_all()
    updated = (
        db.query(LearnGameStop)
        .filter(LearnGameStop.game_slug == "count-with-pip", LearnGameStop.stop_index == 1)
        .first()
    )
    assert updated.rules["show"] == ["apples", "dots", "numbers"]
    _ = client


def test_progress_created_on_first_answer_not_session_start(client, db):
    _user_row, child = _family(db, client, "progress")
    session_id = _start(client, child.id)
    db.expire_all()
    assert db.query(ChildGameProgress).filter(ChildGameProgress.child_id == child.id).first() is None
    end = client.post(f"/api/play-sessions/{session_id}/end", json={
        "end_reason": "unlocked",
        "ended_at": datetime.now(timezone.utc).isoformat(),
    })
    assert end.status_code == 200
    db.expire_all()
    assert db.query(ChildGameProgress).filter(ChildGameProgress.child_id == child.id).first() is None
    session_id = _start(client, child.id)
    play = client.post(f"/api/play-sessions/{session_id}/events", json={"events": [_event()]})
    assert play.status_code == 200, play.text
    db.expire_all()
    progress = db.query(ChildGameProgress).filter(ChildGameProgress.child_id == child.id).first()
    assert progress is not None
    assert progress.last_played_at is not None


def test_coming_soon_session_is_refused(client, db):
    _user_row, child = _family(db, client, "soon")
    row = db.query(LearnGame).filter(LearnGame.slug == "letter-sounds").first()
    row.status = "coming_soon"
    db.commit()
    try:
        response = client.post("/api/play-sessions", json={
            "child_id": child.id,
            "game_slug": "letter-sounds",
            "mode": "together",
            "planned_minutes": 15,
            "tz": "Asia/Kolkata",
        })
        assert response.status_code == 409
        assert response.json()["code"] == "game_not_live"
    finally:
        row.status = "live"
        db.commit()


def test_replaying_earlier_stop_does_not_change_progress(client, db):
    _user_row, child = _family(db, client, "replay")
    db.add(ChildGameProgress(
        child_id=child.id,
        game_slug="count-with-pip",
        current_stop=2,
        current_level=2,
        correct_streak=1,
        wrong_streak=0,
        completed_stops=[1],
        last_played_at=None,
    ))
    db.commit()
    session_id = _start(client, child.id)
    response = client.post(
        f"/api/play-sessions/{session_id}/events",
        json={"events": [_event(correct=True, stop=1, level=1) for _ in range(3)]},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["stars_awarded"] == 3
    assert body["progress"]["current_stop"] == 2
    assert body["progress"]["current_level"] == 2
    assert body["progress"]["completed_stops"] == [1]
    assert body["level_changed"] is None
    assert body["stop_opened"] is None
    db.expire_all()
    progress = db.query(ChildGameProgress).filter(ChildGameProgress.child_id == child.id).first()
    assert progress.current_stop == 2
    assert progress.current_level == 2
    assert progress.correct_streak == 1
    assert progress.wrong_streak == 0
    assert db.query(AnswerEvent).filter(AnswerEvent.session_id == session_id).count() == 3
    current = client.post(
        f"/api/play-sessions/{session_id}/events",
        json={"events": [_event(correct=True, stop=2, level=2), _event(correct=True, stop=0, level=2)]},
    )
    assert current.status_code == 200, current.text
    db.expire_all()
    progress = db.query(ChildGameProgress).filter(ChildGameProgress.child_id == child.id).first()
    assert progress.current_stop == 2
    assert progress.current_level == 3
    assert progress.correct_streak == 0


def test_last_level_of_last_stop_does_not_report_up(client, db):
    _user_row, child = _family(db, client, "laststop")
    db.add(ChildGameProgress(
        child_id=child.id,
        game_slug="count-with-pip",
        current_stop=11,
        current_level=3,
        correct_streak=2,
        wrong_streak=0,
        completed_stops=list(range(1, 11)),
        last_played_at=None,
    ))
    db.commit()
    session_id = _start(client, child.id)
    response = client.post(
        f"/api/play-sessions/{session_id}/events",
        json={"events": [_event(correct=True, stop=11, level=3)]},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["level_changed"] is None
    assert body["stop_opened"] is None
    assert body["progress"]["current_stop"] == 11
    assert body["progress"]["current_level"] == 3
    assert 11 in body["progress"]["completed_stops"]
