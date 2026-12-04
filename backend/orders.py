from fastapi import APIRouter, Depends, HTTPException, Request, status, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session
import json
from datetime import timezone

from database import get_db
from models import Order


router = APIRouter(prefix="/api/orders", tags=["orders"])


class OrderItem(BaseModel):
    id: int
    qty: int
    price: int | None = None
    name: str | None = None


class OrderCreate(BaseModel):
    items: list[OrderItem]
    total: int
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

    total = int(payload.total or 0)
    if total < 0:
        total = 0

    current_user = getattr(request.state, "user", None)
    if user_id is not None and not current_user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")

    items_json = json.dumps([it.model_dump() for it in items], ensure_ascii=False)
    o = Order(
        user_id=current_user.id if current_user else None,
        items_json=items_json,
        total=total,
        fulfillment=fulfillment or None,
        fulfillment_time=ft or None,
        restaurant_id=payload.restaurant_id,
        address=(payload.address or "").strip() or None,
        payment=(payload.payment or "").strip() or None,
        comment=(payload.comment or "").strip() or None,
    )
    db.add(o)
    db.commit()
    db.refresh(o)
    return _payload(o)
