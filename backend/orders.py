from fastapi import APIRouter, Depends, HTTPException, Request, status, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
import json
from datetime import timezone

from database import get_db
from models import LoyaltyTransaction, MenuItem, Order
from loyalty import maximum_redemption, points_balance


router = APIRouter(prefix="/api/orders", tags=["orders"])


class OrderItem(BaseModel):
    id: int = Field(ge=1)
    qty: int = Field(ge=1, le=99)
    price: int | None = None
    name: str | None = None


class OrderCreate(BaseModel):
    items: list[OrderItem]
    total: int | None = None
    points_to_redeem: int = Field(default=0, ge=0)
    fulfillment: str | None = None
    fulfillment_time: str | None = None
    payment: str | None = None
    restaurant_id: int | None = None
    address: str | None = None
    comment: str | None = None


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


@router.get("/mine")
def list_my_orders(request: Request, db: Session = Depends(get_db)):
    current_user = getattr(request.state, "user", None)
    if not current_user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    rows = (
        db.query(Order)
        .filter(Order.user_id == current_user.id)
        .order_by(Order.created_at.desc(), Order.id.desc())
        .all()
    )
    return [_payload(order) for order in rows]


@router.post("")
@router.post("/")
def create_order(
    payload: OrderCreate,
    request: Request,
    user_id: int | None = Query(None),
    db: Session = Depends(get_db),
):
    items = payload.items or []
    if not items:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="items is required")

    fulfillment = (payload.fulfillment or "").strip().lower()
    if fulfillment and fulfillment not in {"delivery", "pickup"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="invalid fulfillment")

    ft = (payload.fulfillment_time or "").strip()
    
    if fulfillment == "delivery":
        addr = (payload.address or "").strip()
        if not addr:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="address is required")

    current_user = getattr(request.state, "user", None)
    if user_id is not None and not current_user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")

    menu_items = {
        item.id: item
        for item in db.query(MenuItem).filter(MenuItem.id.in_({it.id for it in items})).all()
    }
    if len(menu_items) != len({it.id for it in items}):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="One or more menu items were not found")

    order_items = []
    subtotal = 0
    for item in items:
        menu_item = menu_items[item.id]
        if not menu_item.is_active:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="One or more menu items are unavailable")
        discount = min(max(int(menu_item.discount_percent or 0), 0), 90)
        price = max(0, (int(menu_item.price) * (100 - discount) + 50) // 100)
        subtotal += price * item.qty
        order_items.append({
            "id": menu_item.id,
            "qty": item.qty,
            "price": price,
            "name": menu_item.name,
        })

    points_to_redeem = payload.points_to_redeem
    if points_to_redeem and not current_user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Sign in to redeem loyalty points")
    if current_user:
        available_points = points_balance(db, current_user.id)
        if points_to_redeem > available_points:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Insufficient loyalty points")
    if points_to_redeem > maximum_redemption(subtotal):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Redemption exceeds the 75% order limit")

    total = subtotal - points_to_redeem
    items_json = json.dumps(order_items, ensure_ascii=False)
    o = Order(
        user_id=current_user.id if current_user else None,
        items_json=items_json,
        total=total,
        subtotal=subtotal,
        points_redeemed=points_to_redeem,
        fulfillment=fulfillment or None,
        fulfillment_time=ft or None,
        restaurant_id=payload.restaurant_id,
        address=(payload.address or "").strip() or None,
        payment=(payload.payment or "").strip() or None,
        comment=(payload.comment or "").strip() or None,
    )
    db.add(o)
    db.flush()
    if points_to_redeem:
        db.add(LoyaltyTransaction(
            user_id=current_user.id,
            order_id=o.id,
            points=-points_to_redeem,
            kind="redeemed",
        ))
    db.commit()
    db.refresh(o)
    return _payload(o)
