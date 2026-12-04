import json

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import get_db
from models import MenuItem, User, UserCartItem, UserFavorite
from security import get_current_user


router = APIRouter(prefix="/api/user", tags=["user data"])


class CartItemInput(BaseModel):
    id: int
    qty: int = Field(ge=1, le=99)


class CartUpdate(BaseModel):
    items: list[CartItemInput] = Field(max_length=100)


class FavoritesUpdate(BaseModel):
    items: list[int] = Field(max_length=500)


def _menu_payload(item: MenuItem) -> dict:
    try:
        tags = json.loads(item.tags_json or "[]")
    except (TypeError, ValueError):
        tags = []
    return {
        "id": item.id,
        "cat": item.cat,
        "name": item.name,
        "price": item.price,
        "discount_percent": int(getattr(item, "discount_percent", 0) or 0),
        "weight": item.weight or "",
        "badge": item.badge or "",
        "tags": tags if isinstance(tags, list) else [],
        "img": item.img or "",
        "desc": item.desc or "",
        "ingr": item.ingr or "",
        "is_active": bool(item.is_active),
    }


@router.get("/cart")
def get_cart(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rows = (
        db.query(UserCartItem, MenuItem)
        .join(MenuItem, MenuItem.id == UserCartItem.menu_item_id)
        .filter(UserCartItem.user_id == current_user.id, MenuItem.is_active.is_(True))
        .order_by(UserCartItem.id)
        .all()
    )
    return [{**_menu_payload(item), "qty": cart_item.quantity} for cart_item, item in rows]


@router.put("/cart")
def save_cart(
    payload: CartUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    quantities: dict[int, int] = {}
    for item in payload.items:
        quantities[item.id] = quantities.get(item.id, 0) + item.qty
    if any(quantity > 99 for quantity in quantities.values()):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cart item quantity exceeds the limit")

    menu_items = db.query(MenuItem).filter(MenuItem.id.in_(quantities)).all() if quantities else []
    by_id = {item.id: item for item in menu_items if item.is_active}
    if len(by_id) != len(quantities):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cart contains unavailable menu items")

    try:
        db.query(UserCartItem).filter(UserCartItem.user_id == current_user.id).delete(synchronize_session=False)
        db.add_all(
            UserCartItem(user_id=current_user.id, menu_item_id=item_id, quantity=quantity)
            for item_id, quantity in quantities.items()
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    return get_cart(current_user=current_user, db=db)


@router.get("/favorites")
def get_favorites(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return [
        row.menu_item_id
        for row in db.query(UserFavorite)
        .join(MenuItem, MenuItem.id == UserFavorite.menu_item_id)
        .filter(UserFavorite.user_id == current_user.id, MenuItem.is_active.is_(True))
        .order_by(UserFavorite.menu_item_id)
        .all()
    ]


@router.put("/favorites")
def save_favorites(
    payload: FavoritesUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ids = list(dict.fromkeys(payload.items))
    menu_items = db.query(MenuItem).filter(MenuItem.id.in_(ids), MenuItem.is_active.is_(True)).all() if ids else []
    if len(menu_items) != len(ids):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Favorites contain unavailable menu items")
    try:
        db.query(UserFavorite).filter(UserFavorite.user_id == current_user.id).delete(synchronize_session=False)
        db.add_all(UserFavorite(user_id=current_user.id, menu_item_id=item_id) for item_id in ids)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return ids
