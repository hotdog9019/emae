from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from database import get_db
from models import (
    LoyaltyTransaction,
    Order,
    TowerGameDrop,
    TowerGameProgress,
    TowerGameReward,
    TowerGameSession,
    User,
)
from security import get_current_user


router = APIRouter(prefix="/api/loyalty", tags=["loyalty"])

TIERS = (
    {"key": "start", "threshold": 0, "earning_percent": 5},
    {"key": "silver", "threshold": 10_000, "earning_percent": 7},
    {"key": "gold", "threshold": 30_000, "earning_percent": 10},
)
MAX_REDEMPTION_PERCENT = 75
TOWER_GAME_WIDTH = 1000
TOWER_GAME_BASE_LEFT = 320
TOWER_GAME_BASE_WIDTH = 360
TOWER_GAME_MIN_OVERLAP = 34
TOWER_GAME_BLOCKS_PER_POINT = 20
TOWER_GAME_POSITION_TOLERANCE = 100
TOWER_GAME_MIN_DROP_SECONDS = 0.3


class TowerBlockDrop(BaseModel):
    session_id: int = Field(gt=0)
    drop_index: int = Field(ge=0)
    left: int = Field(ge=0, le=TOWER_GAME_WIDTH)


def tier_for_spend(lifetime_spend: int) -> dict:
    spend = max(0, int(lifetime_spend or 0))
    current = TIERS[0]
    for tier in TIERS[1:]:
        if spend >= tier["threshold"]:
            current = tier
        else:
            break
    return current


def maximum_redemption(subtotal: int) -> int:
    return max(0, int(subtotal or 0)) * MAX_REDEMPTION_PERCENT // 100


def earned_points(order_total: int, lifetime_spend: int) -> int:
    rate = tier_for_spend(lifetime_spend)["earning_percent"]
    return max(0, int(order_total or 0)) * rate // 100


def points_balance(db: Session, user_id: int) -> int:
    result = db.query(func.coalesce(func.sum(LoyaltyTransaction.points), 0)).filter(
        LoyaltyTransaction.user_id == user_id
    ).scalar()
    game_result = db.query(func.coalesce(func.sum(TowerGameReward.points), 0)).filter(
        TowerGameReward.user_id == user_id
    ).scalar()
    return int(result or 0) + int(game_result or 0)


def lifetime_spend(db: Session, user_id: int) -> int:
    result = db.query(func.coalesce(func.sum(Order.total), 0)).filter(
        Order.user_id == user_id,
        Order.status == "delivered",
    ).scalar()
    return int(result or 0)


def award_order_points(db: Session, order: Order, spend_before_order: int) -> int:
    if not order.user_id or order.status != "delivered":
        return 0

    existing = db.query(LoyaltyTransaction).filter(
        LoyaltyTransaction.order_id == order.id,
        LoyaltyTransaction.kind == "earned",
    ).first()
    if existing:
        order.points_awarded = existing.points
        return existing.points

    points = earned_points(order.total, spend_before_order)
    if points:
        db.add(LoyaltyTransaction(
            user_id=order.user_id,
            order_id=order.id,
            points=points,
            kind="earned",
        ))
    order.points_awarded = points
    return points


def refund_order_points(db: Session, order: Order) -> int:
    if not order.user_id or order.status != "cancelled" or not order.points_redeemed:
        return 0

    existing = db.query(LoyaltyTransaction).filter(
        LoyaltyTransaction.order_id == order.id,
        LoyaltyTransaction.kind == "refund",
    ).first()
    if existing:
        return existing.points

    db.add(LoyaltyTransaction(
        user_id=order.user_id,
        order_id=order.id,
        points=order.points_redeemed,
        kind="refund",
    ))
    return order.points_redeemed


def account_payload(db: Session, user_id: int) -> dict:
    spent = lifetime_spend(db, user_id)
    tier = tier_for_spend(spent)
    next_tier = next((item for item in TIERS if item["threshold"] > spent), None)
    order_transactions = (
        db.query(LoyaltyTransaction)
        .filter(LoyaltyTransaction.user_id == user_id)
        .order_by(LoyaltyTransaction.created_at.desc(), LoyaltyTransaction.id.desc())
        .limit(25)
        .all()
    )
    game_transactions = (
        db.query(TowerGameReward)
        .filter(TowerGameReward.user_id == user_id)
        .order_by(TowerGameReward.created_at.desc(), TowerGameReward.id.desc())
        .limit(25)
        .all()
    )
    transactions = [
        {
            "id": item.id,
            "order_id": item.order_id,
            "blocks_total": None,
            "points": item.points,
            "kind": item.kind,
            "created_at": item.created_at,
        }
        for item in order_transactions
    ]
    transactions.extend(
        {
            "id": f"game-{item.id}",
            "order_id": None,
            "blocks_total": item.blocks_total,
            "points": item.points,
            "kind": "game_earned",
            "created_at": item.created_at,
        }
        for item in game_transactions
    )

    def transaction_timestamp(item: dict) -> float:
        created_at = item["created_at"]
        if created_at is None:
            return 0
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)
        return created_at.timestamp()

    transactions.sort(key=transaction_timestamp, reverse=True)
    return {
        "points_balance": points_balance(db, user_id),
        "lifetime_spend": spent,
        "tier_key": tier["key"],
        "earning_percent": tier["earning_percent"],
        "next_tier_key": next_tier["key"] if next_tier else None,
        "next_tier_threshold": next_tier["threshold"] if next_tier else None,
        "amount_to_next_tier": next_tier["threshold"] - spent if next_tier else 0,
        "transactions": transactions[:25],
    }


@router.get("/account")
def get_account(request: Request, db: Session = Depends(get_db)):
    current_user = getattr(request.state, "user", None)
    if not current_user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )
    return account_payload(db, current_user.id)


def _tower_progress(db: Session, user_id: int) -> TowerGameProgress:
    progress = db.query(TowerGameProgress).filter(
        TowerGameProgress.user_id == user_id
    ).first()
    if progress:
        return progress
    progress = TowerGameProgress(user_id=user_id)
    db.add(progress)
    db.flush()
    return progress


def _tower_speed_units_per_second(height: int) -> float:
    return (5 + min(max(height, 0) * 0.1, 3)) * 60


def _expected_tower_left(session: TowerGameSession, now: datetime) -> float:
    last_drop_at = session.last_drop_at
    if last_drop_at.tzinfo is None:
        last_drop_at = last_drop_at.replace(tzinfo=timezone.utc)
    elapsed = max(0, (now - last_drop_at).total_seconds())
    max_left = TOWER_GAME_WIDTH - session.top_width
    if max_left <= 0:
        return 0
    cycle_length = max_left * 2
    phase = (elapsed * _tower_speed_units_per_second(session.height)) % cycle_length
    return phase if phase <= max_left else cycle_length - phase


def _tower_game_payload(
    db: Session,
    session: TowerGameSession,
    progress: TowerGameProgress,
    accepted: bool = True,
    points_awarded: int = 0,
) -> dict:
    return {
        "session_id": session.id,
        "drop_index": session.height,
        "tower_left": session.top_left,
        "tower_width": session.top_width,
        "height": session.height,
        "game_over": bool(session.is_over),
        "accepted": accepted,
        "total_blocks": progress.total_blocks,
        "best_height": progress.best_height,
        "points_balance": points_balance(db, progress.user_id),
        "points_awarded": points_awarded,
        "blocks_until_next_point": TOWER_GAME_BLOCKS_PER_POINT
        - progress.total_blocks % TOWER_GAME_BLOCKS_PER_POINT,
    }


@router.post("/game/start")
def start_tower_game(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    progress = _tower_progress(db, current_user.id)
    session = TowerGameSession(
        user_id=current_user.id,
        height=0,
        top_left=TOWER_GAME_BASE_LEFT,
        top_width=TOWER_GAME_BASE_WIDTH,
        last_drop_at=datetime.now(timezone.utc),
        is_over=False,
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    return _tower_game_payload(db, session, progress)


@router.post("/game/drop")
def drop_tower_block(
    payload: TowerBlockDrop,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    session = db.query(TowerGameSession).filter(
        TowerGameSession.id == payload.session_id,
        TowerGameSession.user_id == current_user.id,
    ).first()
    if not session:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Game session not found")

    progress = _tower_progress(db, current_user.id)
    previous_drop = db.query(TowerGameDrop).filter(
        TowerGameDrop.session_id == session.id,
        TowerGameDrop.drop_index == payload.drop_index,
    ).first()
    if previous_drop:
        return _tower_game_payload(
            db,
            session,
            progress,
            accepted=bool(previous_drop.accepted),
            points_awarded=previous_drop.points_awarded,
        )
    if session.is_over:
        return _tower_game_payload(db, session, progress, accepted=False)
    if payload.drop_index != session.height:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Game state is out of sync")

    now = datetime.now(timezone.utc)
    last_drop_at = session.last_drop_at
    if last_drop_at.tzinfo is None:
        last_drop_at = last_drop_at.replace(tzinfo=timezone.utc)
    elapsed = (now - last_drop_at).total_seconds()
    if elapsed < TOWER_GAME_MIN_DROP_SECONDS:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Wait for the moving block")

    max_left = TOWER_GAME_WIDTH - session.top_width
    if payload.left > max_left:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Block position is outside the stage")
    expected_left = _expected_tower_left(session, now)
    if abs(payload.left - expected_left) > TOWER_GAME_POSITION_TOLERANCE:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Block position does not match the game")

    overlap_left = max(payload.left, session.top_left)
    overlap_right = min(payload.left + session.top_width, session.top_left + session.top_width)
    overlap_width = overlap_right - overlap_left
    if overlap_width < TOWER_GAME_MIN_OVERLAP:
        session.is_over = True
        db.add(TowerGameDrop(
            session_id=session.id,
            drop_index=payload.drop_index,
            requested_left=payload.left,
            top_left=session.top_left,
            top_width=session.top_width,
            height=session.height,
            accepted=False,
        ))
        db.commit()
        return _tower_game_payload(db, session, progress, accepted=False)

    session.top_left = overlap_left
    session.top_width = overlap_width
    session.height += 1
    session.last_drop_at = now
    progress.total_blocks += 1
    progress.best_height = max(progress.best_height, session.height)
    points_awarded = int(progress.total_blocks % TOWER_GAME_BLOCKS_PER_POINT == 0)
    if points_awarded:
        db.add(TowerGameReward(
            user_id=current_user.id,
            blocks_total=progress.total_blocks,
            points=points_awarded,
        ))
    db.add(TowerGameDrop(
        session_id=session.id,
        drop_index=payload.drop_index,
        requested_left=payload.left,
        top_left=session.top_left,
        top_width=session.top_width,
        height=session.height,
        accepted=True,
        points_awarded=points_awarded,
    ))
    db.commit()
    return _tower_game_payload(db, session, progress, points_awarded=points_awarded)
