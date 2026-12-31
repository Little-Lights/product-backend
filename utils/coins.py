"""The coin jar. Coins only change through coin_ledger rows:
EARN_ROUTINE (a grown-up said yes to a coin request) and EARN_GAME (the server
graded a game the child won) add coins. SPEND_SHOP and SPEND_TREAT (the child
chose to spend) take coins away. Nothing else ever removes coins: notes, skips,
feelings, a lost game and "not yet" never touch the jar. (kind, ref_id) is unique,
so an earn or spend is counted once even if the app sends it twice.
"""
from datetime import datetime
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from db.models import CoinLedger, CoinPrefs

HELP_CHOICES = ("SELF", "LITTLE", "TOGETHER")
GAME_WIN_COINS = 5
ANSWER_COIN = 1


def iso(value: Any) -> Optional[str]:
    return value.isoformat() if value else None


def prefs_for(db: Session, child_id: int, lock: bool = False) -> Any:
    """The child's coin_prefs row, made with 0 coins the first time. lock=True holds it until commit (Postgres)."""
    query = db.query(CoinPrefs).filter(CoinPrefs.child_id == child_id)
    bind = db.get_bind()
    if lock and bind is not None and bind.dialect.name == "postgresql":
        query = query.with_for_update()
    prefs: Any = query.first()
    if prefs is None:
        prefs = CoinPrefs(child_id=child_id, coins=0, auto_approve=False)
        db.add(prefs)
        db.flush()
    return prefs


def jar_dict(prefs: Any) -> Dict[str, Any]:
    return {"coins": int(prefs.coins or 0), "goal_reward_id": prefs.goal_reward_id}


def request_dict(row: Any) -> Dict[str, Any]:
    return {
        "id": row.id,
        "child_id": row.child_id,
        "routine_id": row.routine_id,
        "day_item_id": row.day_item_id,
        "on_date": iso(row.on_date),
        "help_choice": row.help_choice,
        "coins": row.coins,
        "bonus": row.bonus,
        "earns": earn_amount(row),
        "status": row.status,
        "requested_at": iso(row.requested_at),
        "decided_by": row.decided_by,
        "decided_at": iso(row.decided_at),
        "decided_via": row.decided_via,
    }


def earn_amount(row: Any) -> int:
    # The routine's bonus is only added when the child did it by themselves.
    bonus = int(row.bonus or 0) if row.help_choice == "SELF" else 0
    return int(row.coins or 0) + bonus


def grant(db: Session, row: Any, user_id: Optional[int], via: str) -> Any:
    """Approve a coin request and add its coins once. Returns the child's prefs row."""
    prefs = prefs_for(db, row.child_id, lock=True)
    if row.status == "APPROVED":
        return prefs
    amount = earn_amount(row)
    already = db.query(CoinLedger.id).filter(CoinLedger.kind == "EARN_ROUTINE", CoinLedger.ref_id == row.id).first()
    if already is None and amount > 0:
        db.add(CoinLedger(
            child_id=row.child_id,
            delta=amount,
            kind="EARN_ROUTINE",
            ref_id=row.id,
            subject_id=str(row.routine_id) if row.routine_id is not None else row.id,
            created_by=user_id,
        ))
        prefs.coins = int(prefs.coins or 0) + amount
    row.status = "APPROVED"
    row.decided_by = user_id
    row.decided_at = datetime.now()
    row.decided_via = via
    return prefs


class NotEnoughCoins(Exception):
    pass


class ReusedId(Exception):
    pass


def grant_answer(db: Session, child_id: int, ref_id: str, subject_id: str, user_id: Optional[int]) -> tuple:
    """Add one coin for a right answer. The same ref_id pays once, so a retry is not a second point."""
    prefs = prefs_for(db, child_id, lock=True)
    already = db.query(CoinLedger.id).filter(CoinLedger.kind == "EARN_GAME", CoinLedger.ref_id == ref_id).first()
    if already is not None or ANSWER_COIN < 1:
        return prefs, 0
    db.add(CoinLedger(
        child_id=child_id,
        delta=ANSWER_COIN,
        kind="EARN_GAME",
        ref_id=ref_id,
        subject_id=subject_id,
        created_by=user_id,
    ))
    prefs.coins = int(prefs.coins or 0) + ANSWER_COIN
    return prefs, ANSWER_COIN


def grant_game(db: Session, child_id: int, ref_id: str, subject_id: str, user_id: Optional[int]) -> tuple:
    """Add GAME_WIN_COINS once for this ref_id. Returns (prefs, coins_earned). The same ref pays 0."""
    prefs = prefs_for(db, child_id, lock=True)
    already = db.query(CoinLedger.id).filter(CoinLedger.kind == "EARN_GAME", CoinLedger.ref_id == ref_id).first()
    if already is not None or GAME_WIN_COINS < 1:
        return prefs, 0
    db.add(CoinLedger(
        child_id=child_id,
        delta=GAME_WIN_COINS,
        kind="EARN_GAME",
        ref_id=ref_id,
        subject_id=subject_id,
        created_by=user_id,
    ))
    prefs.coins = int(prefs.coins or 0) + GAME_WIN_COINS
    return prefs, GAME_WIN_COINS


def grant_learn_game(
    db: Session,
    child_id: int,
    kind: str,
    ref_id: str,
    subject_id: str,
    user_id: Optional[int],
    amount: int,
) -> tuple:
    """Add learn-game stars to the coin jar. The same kind and ref_id pays once. Amount may be a partial cap award."""
    prefs = prefs_for(db, child_id, lock=True)
    already = db.query(CoinLedger.id).filter(CoinLedger.kind == kind, CoinLedger.ref_id == ref_id).first()
    if already is not None or amount < 1:
        return prefs, 0
    db.add(CoinLedger(
        child_id=child_id,
        delta=amount,
        kind=kind,
        ref_id=ref_id,
        subject_id=subject_id,
        created_by=user_id,
    ))
    prefs.coins = int(prefs.coins or 0) + amount
    return prefs, amount


def spend(db: Session, child_id: int, cost: int, kind: str, ref_id: str, subject_id: str, user_id: int) -> tuple:
    """Take coins for something the child chose. Returns (prefs, created). Same ref_id again = no second charge."""
    existing: Any = db.query(CoinLedger).filter(CoinLedger.kind == kind, CoinLedger.ref_id == ref_id).first()
    prefs = prefs_for(db, child_id, lock=True)
    if existing is not None:
        if existing.child_id != child_id or existing.subject_id != subject_id or existing.delta != -cost:
            raise ReusedId()
        return prefs, False
    if cost < 1 or int(prefs.coins or 0) < cost:
        raise NotEnoughCoins()
    prefs.coins = int(prefs.coins or 0) - cost
    db.add(CoinLedger(child_id=child_id, delta=-cost, kind=kind, ref_id=ref_id, subject_id=subject_id, created_by=user_id))
    return prefs, True
