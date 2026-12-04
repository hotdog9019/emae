from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from database import get_db
from models import Order, User
from security import require_admin
from loyalty import award_order_points, lifetime_spend, refund_order_points
import json


router = APIRouter(prefix="/api/admin/orders", tags=["admin"])

class OrderUpdate(BaseModel):
    status: Literal["pending", "confirmed", "cooking", "ready", "on_the_way", "delivered", "cancelled"] | None = None
    estimated_minutes: int | None = Field(default=None, ge=0, le=240)


def _payload(o: Order) -> dict:
    items = []
    try:
        items = json.loads(o.items_json or "[]")
        if not isinstance(items, list):
            items = []
    except Exception:
        items = []
    estimated_ready_at = o.estimated_ready_at
    if estimated_ready_at and estimated_ready_at.tzinfo is None:
        estimated_ready_at = estimated_ready_at.replace(tzinfo=timezone.utc)
    return {
        "id": o.id,
        "user_id": o.user_id,
        "items": items,
        "total": o.total,
        "subtotal": getattr(o, "subtotal", o.total),
        "points_redeemed": getattr(o, "points_redeemed", 0),
        "points_awarded": getattr(o, "points_awarded", 0),
        "fulfillment": o.fulfillment,
        "fulfillment_time": o.fulfillment_time,
        "restaurant_id": getattr(o, "restaurant_id", None),
        "address": o.address,
        "payment": o.payment,
        "comment": o.comment,
        "status": o.status or "pending",
        "estimated_ready_at": estimated_ready_at,
        "created_at": o.created_at,
    }


@router.get("/")
def list_orders(
    admin_id: int = Query(...),
    current_admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if admin_id != current_admin.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid admin identity")
    rows = db.query(Order).order_by(Order.created_at.desc(), Order.id.desc()).all()
    return [_payload(o) for o in rows]


@router.put("/{order_id}")
def update_order(
    order_id: int,
    payload: OrderUpdate,
    admin_id: int = Query(...),
    current_admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if admin_id != current_admin.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid admin identity")
    order = db.query(Order).filter(Order.id == order_id).first()
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")

    data = payload.model_dump(exclude_unset=True)
    if not data:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No order fields provided")
    if "status" in data and data["status"] is not None:
        previous_status = order.status or "pending"
        next_status = data["status"]
        if previous_status in {"delivered", "cancelled"} and next_status != previous_status:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="A completed order cannot change status")
        spend_before_order = lifetime_spend(db, order.user_id) if order.user_id and next_status == "delivered" and previous_status != "delivered" else 0
        order.status = next_status
        if next_status == "delivered" and previous_status != "delivered":
            award_order_points(db, order, spend_before_order)
        elif next_status == "cancelled" and previous_status != "cancelled":
            refund_order_points(db, order)
        if order.status in {"delivered", "cancelled"}:
            order.estimated_ready_at = None
    if "estimated_minutes" in data:
        minutes = data["estimated_minutes"]
        order.estimated_ready_at = (
            datetime.now(timezone.utc) + timedelta(minutes=minutes)
            if minutes and order.status not in {"delivered", "cancelled"}
            else None
        )
    db.commit()
    db.refresh(order)
    return _payload(order)
