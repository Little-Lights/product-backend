"""Coins: asking for coins after a routine, a grown-up saying yes, the jar,
Pip's shop, real-life rewards and treat tickets (screens s058-s069, s092, s096, s097).

Coins only move through utils/coins.py. Nothing here takes coins away except the
child choosing to spend them (shop or treat). "Not yet" and skipping never remove
coins. The app makes a UUID for each request, buy and treat, so sending twice is safe.

Child mode (utils/child_mode_guard.py) may: ask for coins, read the jar, rewards,
treats and items, buy in the shop, swap coins for a treat, pick a goal or what Pip
wears, and pass the tablet to a grown-up to hold-to-approve (via TABLET_HOLD).
"""
from datetime import date, datetime
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from db.models import ChildItem, CoinLedger, CoinRequest, DayItem, Reward, Routine, TreatRequest, User, get_db
from routers.child import access_level, require_verified
from schemas.coins import ApproveAllBody, CoinRequestCreate, DecideBody, PrefsUpdate, RewardCreate, RewardUpdate, ShopBuy, TreatCreate
from utils.auth import get_current_user
from utils.child_pin import SESSION_KEY
from utils.coins import NotEnoughCoins, ReusedId, grant, iso, jar_dict, prefs_for, request_dict, spend
from utils.errors import error_response, rate_limited_response
from utils.rate_limit import hit
from utils.notify import notify_circle, safe_notify
from utils.shop import SHOP, find_item

router = APIRouter(prefix="/api/coins")

EDITORS = ("owner", "parent")


def child_mode_of(request: Request) -> Optional[dict]:
    value = request.session.get(SESSION_KEY) if "session" in request.scope else None
    return value if isinstance(value, dict) else None


def _access(db: Session, user: Any, child_id: int) -> tuple:
    from db.models import Child

    child: Any = db.query(Child).filter(Child.id == child_id).first()
    return child, (access_level(db, user, child) if child is not None else None)


def _uid(user: Any) -> int:
    return int(user.id)


def _no_child() -> JSONResponse:
    return error_response(status.HTTP_404_NOT_FOUND, "Child not found", "child_not_found")


def _not_editor() -> JSONResponse:
    return error_response(status.HTTP_403_FORBIDDEN, "Only a parent can do that.", "not_allowed")


def _reused() -> JSONResponse:
    return error_response(status.HTTP_409_CONFLICT, "That id was already used for something else.", "idempotency_conflict")


def _limited(db: Session, key: str, limit: int) -> Optional[JSONResponse]:
    result = hit(db, key, limit, 3600)
    return None if result.allowed else rate_limited_response(result.retry_after)


def reward_dict(row: Any) -> Dict[str, Any]:
    return {
        "id": row.id, "child_id": row.child_id, "name": row.name, "pic": row.pic, "cost": row.cost,
        "giver_label": row.giver_label, "active": bool(row.active),
    }


def treat_dict(row: Any, prefs: Any, reward: Any = None) -> Dict[str, Any]:
    return {
        "id": row.id, "child_id": row.child_id, "reward_id": row.reward_id, "status": row.status,
        "reward": reward_dict(reward) if reward is not None else None,
        "asked_at": iso(row.asked_at), "done_by": row.done_by, "done_at": iso(row.done_at),
        "jar": jar_dict(prefs),
    }


def _owned(db: Session, child_id: int) -> list:
    rows: Any = db.query(ChildItem).filter(ChildItem.child_id == child_id).order_by(ChildItem.id).all()
    return [{"item_id": row.item_id, "bought_at": iso(row.bought_at)} for row in rows]


def pending_for_day(db: Session, child_id: int, day: date) -> list:
    rows: Any = db.query(CoinRequest).filter(
        CoinRequest.child_id == child_id, CoinRequest.on_date == day, CoinRequest.status == "PENDING"
    ).order_by(CoinRequest.requested_at, CoinRequest.id).all()
    return [request_dict(row) for row in rows]


# ---------- coin requests ----------


def _same_request(row: Any, data: CoinRequestCreate, routine: Any) -> bool:
    return (
        row.child_id == data.child_id and row.routine_id == routine.id and row.day_item_id == data.day_item_id
        and row.on_date == data.on_date and row.help_choice == data.help_choice
    )


@router.post("/requests", response_model=None)
def create_request(
    data: CoinRequestCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """The child finished a routine: ask for its coins. Paid at once if the parent turned on auto-approve."""
    require_verified(current_user)
    child, access = _access(db, current_user, data.child_id)
    if child is None or access is None:
        return _no_child()
    item: Any = None
    if data.day_item_id is not None:
        item = db.query(DayItem).filter(DayItem.id == data.day_item_id, DayItem.child_id == child.id).first()
        if item is None:
            return error_response(status.HTTP_404_NOT_FOUND, "Day item not found", "day_item_not_found")
    routine_id = data.routine_id if data.routine_id is not None else (item.routine_id if item is not None else None)
    if item is not None and item.routine_id is not None and data.routine_id is not None and item.routine_id != data.routine_id:
        return error_response(status.HTTP_400_BAD_REQUEST, "That day item is a different routine.", "routine_mismatch")
    routine: Any = db.query(Routine).filter(Routine.id == routine_id, Routine.child_id == child.id).first() if routine_id else None
    if routine is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Routine not found", "routine_not_found")
    existing: Any = db.query(CoinRequest).filter(CoinRequest.id == data.id).first()
    if existing is not None:
        if not _same_request(existing, data, routine):
            return _reused()
        prefs = prefs_for(db, child.id)
        db.commit()
        return {"request": request_dict(existing), "jar": jar_dict(prefs)}
    if int(routine.coins or 0) < 1:
        return error_response(status.HTTP_409_CONFLICT, "This routine has no coins.", "no_coins")
    limited = _limited(db, f"coin-request:user:{current_user.id}", 120)
    if limited:
        return limited
    row: Any = CoinRequest(
        id=data.id, child_id=child.id, routine_id=routine.id, day_item_id=data.day_item_id, on_date=data.on_date,
        help_choice=data.help_choice, coins=int(routine.coins), bonus=int(routine.bonus or 0), status="PENDING",
    )
    db.add(row)
    prefs = prefs_for(db, child.id, lock=True)
    if prefs.auto_approve:
        prefs = grant(db, row, None, "AUTO")
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        saved: Any = db.query(CoinRequest).filter(CoinRequest.id == data.id).first()
        if saved is None or not _same_request(saved, data, routine):
            return _reused()
        prefs = prefs_for(db, child.id)
        db.commit()
        return {"request": request_dict(saved), "jar": jar_dict(prefs)}
    db.refresh(row)
    db.refresh(prefs)
    if row.status == "PENDING":
        child_row = child
        name = (child_row.name or "").split()[0] if child_row.name else "Your child"
        safe_notify(
            notify_circle,
            db,
            child_row,
            skip_id=current_user.id,
            category="activity",
            kind="coins_waiting",
            title="Waiting for you",
            body=f"{name} finished {routine.name} and is waiting for coins.",
            href="/(tabs)/today/waiting",
            actor_id=current_user.id,
            data={"request_id": row.id, "routine_id": routine.id},
        )
    return JSONResponse({"request": request_dict(row), "jar": jar_dict(prefs)}, status_code=status.HTTP_201_CREATED)


@router.get("/children/{child_id}/requests", response_model=None)
def list_requests(
    child_id: int,
    status_filter: Optional[str] = None,
    on_date: Optional[date] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Coin requests, newest first. status_filter=PENDING gives the 'Waiting for you' list."""
    require_verified(current_user)
    child, access = _access(db, current_user, child_id)
    if child is None or access is None:
        return _no_child()
    if status_filter is not None and status_filter not in ("PENDING", "APPROVED", "NOT_YET"):
        return error_response(status.HTTP_400_BAD_REQUEST, "status_filter must be PENDING, APPROVED or NOT_YET", "bad_status")
    query = db.query(CoinRequest).filter(CoinRequest.child_id == child.id)
    if status_filter:
        query = query.filter(CoinRequest.status == status_filter)
    if on_date:
        query = query.filter(CoinRequest.on_date == on_date)
    rows: Any = query.order_by(CoinRequest.requested_at.desc(), CoinRequest.id).limit(100).all()
    total = sum(row_earn["earns"] for row_earn in (request_dict(row) for row in rows) if row_earn["status"] == "PENDING")
    return {"child_id": child.id, "requests": [request_dict(row) for row in rows], "pending_coins": total}


@router.post("/requests/{request_id}/decide", response_model=None)
def decide_request(
    request_id: str,
    body: DecideBody,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Yes (pays the coins once) or not yet (nothing is taken away). A yes can't be undone."""
    require_verified(current_user)
    row: Any = db.query(CoinRequest).filter(CoinRequest.id == request_id).first()
    child, access = _access(db, current_user, row.child_id) if row is not None else (None, None)
    if row is None or access is None or row.child_id != body.child_id:
        return error_response(status.HTTP_404_NOT_FOUND, "Coin request not found", "coin_request_not_found")
    if child_mode_of(request) is not None:
        # On the tablet a grown-up holds the button; the child can't change the help level.
        if body.via != "TABLET_HOLD" or body.help_choice is not None:
            return error_response(status.HTTP_403_FORBIDDEN, "Child mode can't do that.", "child_mode")
    elif access not in EDITORS:
        return _not_editor()
    if row.status != "APPROVED" and body.help_choice is not None:
        row.help_choice = body.help_choice
    if row.status == "PENDING":
        if body.decision == "APPROVED":
            prefs = grant(db, row, _uid(current_user), body.via)
        else:
            row.status, row.decided_by, row.decided_at, row.decided_via = "NOT_YET", current_user.id, datetime.now(), body.via
            prefs = prefs_for(db, row.child_id)
    elif row.status == "NOT_YET" and body.decision == "APPROVED":
        prefs = grant(db, row, _uid(current_user), body.via)
    else:
        prefs = prefs_for(db, row.child_id)
    db.commit()
    db.refresh(row)
    db.refresh(prefs)
    return {"request": request_dict(row), "jar": jar_dict(prefs)}


@router.post("/requests/approve-all", response_model=None)
def approve_all(
    data: ApproveAllBody,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """'Give all N coins' on the Waiting for you list."""
    require_verified(current_user)
    child, access = _access(db, current_user, data.child_id)
    if child is None or access is None:
        return _no_child()
    if access not in EDITORS:
        return _not_editor()
    ids = list(dict.fromkeys(data.ids))
    rows: Any = db.query(CoinRequest).filter(CoinRequest.id.in_(ids)).all()
    if len(rows) != len(ids) or any(row.child_id != child.id for row in rows):
        return error_response(status.HTTP_404_NOT_FOUND, "Coin request not found", "coin_request_not_found")
    prefs = prefs_for(db, child.id, lock=True)
    for row in rows:
        if row.status != "APPROVED":
            prefs = grant(db, row, current_user.id, "PHONE")
    db.commit()
    db.refresh(prefs)
    return {"requests": [request_dict(row) for row in rows], "jar": jar_dict(prefs)}


# ---------- jar, ledger, prefs ----------


@router.get("/children/{child_id}/jar", response_model=None)
def read_jar(child_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Coins in the jar, the goal being saved for, and whether coins are given without asking."""
    require_verified(current_user)
    child, access = _access(db, current_user, child_id)
    if child is None or access is None:
        return _no_child()
    prefs = prefs_for(db, child.id)
    db.commit()
    goal: Any = db.query(Reward).filter(Reward.id == prefs.goal_reward_id, Reward.child_id == child.id).first() if prefs.goal_reward_id else None
    return {
        "child_id": child.id, **jar_dict(prefs), "auto_approve": bool(prefs.auto_approve), "wear": prefs.wear,
        "goal": reward_dict(goal) if goal is not None and goal.active else None,
    }


@router.get("/children/{child_id}/ledger", response_model=None)
def read_ledger(
    child_id: int, limit: int = 50, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    """Every coin in and out, newest first (grown-ups only)."""
    require_verified(current_user)
    child, access = _access(db, current_user, child_id)
    if child is None or access is None:
        return _no_child()
    rows: Any = db.query(CoinLedger).filter(CoinLedger.child_id == child.id).order_by(
        CoinLedger.created_at.desc(), CoinLedger.id.desc()
    ).limit(max(1, min(limit, 200))).all()
    return {"child_id": child.id, "entries": [
        {"id": r.id, "delta": r.delta, "kind": r.kind, "subject_id": r.subject_id, "created_by": r.created_by,
         "created_at": iso(r.created_at)} for r in rows
    ]}


@router.patch("/children/{child_id}/prefs", response_model=None)
def update_prefs(
    child_id: int,
    data: PrefsUpdate,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Parents: auto_approve. The child (in child mode) or a parent: goal_reward_id and wear."""
    require_verified(current_user)
    child, access = _access(db, current_user, child_id)
    if child is None or access is None:
        return _no_child()
    changes = data.model_dump(exclude_unset=True)
    if not changes:
        return error_response(status.HTTP_400_BAD_REQUEST, "Nothing to change", "nothing_to_change")
    if child_mode_of(request) is not None:
        if "auto_approve" in changes:
            return error_response(status.HTTP_403_FORBIDDEN, "Child mode can't do that.", "child_mode")
    elif access not in EDITORS:
        return _not_editor()
    if changes.get("auto_approve", False) is None:
        return error_response(status.HTTP_400_BAD_REQUEST, "auto_approve must be true or false", "field_required")
    if changes.get("wear") is not None:
        owned = db.query(ChildItem.id).filter(ChildItem.child_id == child.id, ChildItem.item_id == changes["wear"]).first()
        if find_item(changes["wear"]) is None or owned is None:
            return error_response(status.HTTP_400_BAD_REQUEST, "That item isn't in Pip's room yet.", "item_not_owned")
    if changes.get("goal_reward_id") is not None:
        reward: Any = db.query(Reward).filter(Reward.id == changes["goal_reward_id"], Reward.child_id == child.id).first()
        if reward is None or not reward.active:
            return error_response(status.HTTP_404_NOT_FOUND, "Reward not found", "reward_not_found")
    prefs = prefs_for(db, child.id)
    for field, value in changes.items():
        setattr(prefs, field, value)
    db.commit()
    db.refresh(prefs)
    return {"child_id": child.id, **jar_dict(prefs), "auto_approve": bool(prefs.auto_approve), "wear": prefs.wear}


# ---------- Pip's shop ----------


@router.get("/shop", response_model=None)
def shop_catalogue(current_user: User = Depends(get_current_user)):
    return {"items": [dict(item) for item in SHOP]}


@router.get("/children/{child_id}/items", response_model=None)
def owned_items(child_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """What is in Pip's room and what Pip wears."""
    require_verified(current_user)
    child, access = _access(db, current_user, child_id)
    if child is None or access is None:
        return _no_child()
    prefs = prefs_for(db, child.id)
    db.commit()
    return {"child_id": child.id, "owned": _owned(db, child.id), "wear": prefs.wear, "jar": jar_dict(prefs)}


@router.post("/shop/buy", response_model=None)
def buy_item(data: ShopBuy, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_verified(current_user)
    child, access = _access(db, current_user, data.child_id)
    if child is None or access is None:
        return _no_child()
    item = find_item(data.item_id)
    if item is None:
        return error_response(status.HTTP_400_BAD_REQUEST, "That isn't in the shop.", "unknown_item")
    replay = db.query(CoinLedger.id).filter(CoinLedger.kind == "SPEND_SHOP", CoinLedger.ref_id == data.id).first()
    if replay is None:
        if db.query(ChildItem.id).filter(ChildItem.child_id == child.id, ChildItem.item_id == data.item_id).first():
            return error_response(status.HTTP_409_CONFLICT, "Pip already has that.", "already_owned")
        limited = _limited(db, f"shop-buy:user:{current_user.id}", 60)
        if limited:
            return limited
    try:
        prefs, created = spend(db, child.id, int(item["cost"]), "SPEND_SHOP", data.id, data.item_id, _uid(current_user))
    except NotEnoughCoins:
        db.rollback()
        return error_response(status.HTTP_409_CONFLICT, "Not enough coins yet.", "not_enough_coins")
    except ReusedId:
        db.rollback()
        return _reused()
    if created:
        db.add(ChildItem(child_id=child.id, item_id=data.item_id))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return error_response(status.HTTP_409_CONFLICT, "Pip already has that.", "already_owned")
    db.refresh(prefs)
    return {"jar": jar_dict(prefs), "owned": _owned(db, child.id)}


# ---------- rewards ----------


@router.get("/children/{child_id}/rewards", response_model=None)
def list_rewards(
    child_id: int, request: Request, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    """Rewards and their cost. Child mode only sees the active ones."""
    require_verified(current_user)
    child, access = _access(db, current_user, child_id)
    if child is None or access is None:
        return _no_child()
    query = db.query(Reward).filter(Reward.child_id == child.id)
    if child_mode_of(request) is not None:
        query = query.filter(Reward.active == True)  # noqa: E712
    rows: Any = query.order_by(Reward.id).all()
    prefs = prefs_for(db, child.id)
    db.commit()
    return {"child_id": child.id, "rewards": [reward_dict(row) for row in rows], "jar": jar_dict(prefs)}


@router.post("/rewards", status_code=status.HTTP_201_CREATED, response_model=None)
def create_reward(data: RewardCreate, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_verified(current_user)
    child, access = _access(db, current_user, data.child_id)
    if child is None or access is None:
        return _no_child()
    if access not in EDITORS:
        return _not_editor()
    limited = _limited(db, f"reward-create:user:{current_user.id}", 30)
    if limited:
        return limited
    row = Reward(child_id=child.id, created_by=current_user.id, active=True, **data.model_dump(exclude={"child_id"}))
    db.add(row)
    db.commit()
    db.refresh(row)
    return JSONResponse(reward_dict(row), status_code=status.HTTP_201_CREATED)


def _editable_reward(db: Session, user: Any, reward_id: int) -> Any:
    row: Any = db.query(Reward).filter(Reward.id == reward_id).first()
    if row is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Reward not found", "reward_not_found")
    _, access = _access(db, user, row.child_id)
    if access is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Reward not found", "reward_not_found")
    if access not in EDITORS:
        return _not_editor()
    return row


@router.patch("/rewards/{reward_id}", response_model=None)
def update_reward(
    reward_id: int, data: RewardUpdate, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    require_verified(current_user)
    row = _editable_reward(db, current_user, reward_id)
    if isinstance(row, JSONResponse):
        return row
    changes = data.model_dump(exclude_unset=True)
    if not changes:
        return error_response(status.HTTP_400_BAD_REQUEST, "Nothing to change", "nothing_to_change")
    if any(value is None for value in changes.values()):
        return error_response(status.HTTP_400_BAD_REQUEST, "Fields can't be empty", "field_required")
    for field, value in changes.items():
        setattr(row, field, value)
    db.commit()
    db.refresh(row)
    return reward_dict(row)


@router.delete("/rewards/{reward_id}", response_model=None)
def delete_reward(reward_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Deletes it. If a treat ticket already used it, it is switched off instead so the history stays."""
    require_verified(current_user)
    row = _editable_reward(db, current_user, reward_id)
    if isinstance(row, JSONResponse):
        return row
    body = reward_dict(row)
    prefs = prefs_for(db, row.child_id)
    if prefs.goal_reward_id == row.id:
        prefs.goal_reward_id = None
    if db.query(TreatRequest.id).filter(TreatRequest.reward_id == row.id).first():
        row.active = False
        body["active"] = False
        body["kept_for_history"] = True
    else:
        db.delete(row)
        body["kept_for_history"] = False
    db.commit()
    return body


# ---------- treats ----------


@router.get("/children/{child_id}/treats", response_model=None)
def list_treats(
    child_id: int,
    status_filter: Optional[str] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_verified(current_user)
    child, access = _access(db, current_user, child_id)
    if child is None or access is None:
        return _no_child()
    if status_filter is not None and status_filter not in ("ASKED", "DONE"):
        return error_response(status.HTTP_400_BAD_REQUEST, "status_filter must be ASKED or DONE", "bad_status")
    query = db.query(TreatRequest).filter(TreatRequest.child_id == child.id)
    if status_filter:
        query = query.filter(TreatRequest.status == status_filter)
    rows: Any = query.order_by(TreatRequest.asked_at.desc(), TreatRequest.id).limit(20).all()
    prefs = prefs_for(db, child.id)
    db.commit()
    rewards = {r.id: r for r in db.query(Reward).filter(Reward.id.in_([row.reward_id for row in rows])).all()} if rows else {}
    return {"child_id": child.id, "treats": [treat_dict(row, prefs, rewards.get(row.reward_id)) for row in rows]}


@router.post("/treats", response_model=None)
def ask_treat(data: TreatCreate, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Swap coins for a reward (a grown-up holds to say yes in the app). Coins go once per id."""
    require_verified(current_user)
    child, access = _access(db, current_user, data.child_id)
    if child is None or access is None:
        return _no_child()
    reward: Any = db.query(Reward).filter(Reward.id == data.reward_id, Reward.child_id == child.id).first()
    if reward is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Reward not found", "reward_not_found")
    existing: Any = db.query(TreatRequest).filter(TreatRequest.id == data.id).first()
    if existing is not None:
        if existing.child_id != child.id or existing.reward_id != reward.id:
            return _reused()
        prefs = prefs_for(db, child.id)
        db.commit()
        return treat_dict(existing, prefs, reward)
    if not reward.active:
        return error_response(status.HTTP_404_NOT_FOUND, "Reward not found", "reward_not_found")
    limited = _limited(db, f"treat:user:{current_user.id}", 30)
    if limited:
        return limited
    try:
        prefs, _ = spend(db, child.id, int(reward.cost), "SPEND_TREAT", data.id, str(reward.id), _uid(current_user))
    except NotEnoughCoins:
        db.rollback()
        return error_response(status.HTTP_409_CONFLICT, "Not enough coins yet.", "not_enough_coins")
    except ReusedId:
        db.rollback()
        return _reused()
    row = TreatRequest(id=data.id, child_id=child.id, reward_id=reward.id, status="ASKED")
    db.add(row)
    if prefs.goal_reward_id == reward.id:
        prefs.goal_reward_id = None
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return _reused()
    db.refresh(row)
    db.refresh(prefs)
    return JSONResponse(treat_dict(row, prefs, reward), status_code=status.HTTP_201_CREATED)


@router.post("/treats/{treat_id}/done", response_model=None)
def finish_treat(treat_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """A grown-up marks the treat as given. Safe to repeat."""
    require_verified(current_user)
    row: Any = db.query(TreatRequest).filter(TreatRequest.id == treat_id).first()
    _, access = _access(db, current_user, row.child_id) if row is not None else (None, None)
    if row is None or access is None:
        return error_response(status.HTTP_404_NOT_FOUND, "Treat not found", "treat_not_found")
    if row.status != "DONE":
        row.status, row.done_by, row.done_at = "DONE", current_user.id, datetime.now()
        db.commit()
        db.refresh(row)
    reward: Any = db.query(Reward).filter(Reward.id == row.reward_id).first()
    prefs = prefs_for(db, row.child_id)
    db.commit()
    return treat_dict(row, prefs, reward)
