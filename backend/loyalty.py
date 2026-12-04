from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from database import get_db
from models import LoyaltyTransaction, Order


router = APIRouter(prefix="/api/loyalty", tags=["loyalty"])

TIERS = (
    {"key": "start", "threshold": 0, "earning_percent": 5},
    {"key": "silver", "threshold": 10_000, "earning_percent": 7},
    {"key": "gold", "threshold": 30_000, "earning_percent": 10},
)
MAX_REDEMPTION_PERCENT = 75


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
    return int(result or 0)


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
    transactions = (
        db.query(LoyaltyTransaction)
        .filter(LoyaltyTransaction.user_id == user_id)
        .order_by(LoyaltyTransaction.created_at.desc(), LoyaltyTransaction.id.desc())
        .limit(25)
        .all()
    )
    return {
        "points_balance": points_balance(db, user_id),
        "lifetime_spend": spent,
        "tier_key": tier["key"],
        "earning_percent": tier["earning_percent"],
        "next_tier_key": next_tier["key"] if next_tier else None,
        "next_tier_threshold": next_tier["threshold"] if next_tier else None,
        "amount_to_next_tier": next_tier["threshold"] - spent if next_tier else 0,
        "transactions": [
            {
                "id": item.id,
                "order_id": item.order_id,
                "points": item.points,
                "kind": item.kind,
                "created_at": item.created_at,
            }
            for item in transactions
        ],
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
