from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel
from sqlalchemy.orm import Session
from sqlalchemy import desc
from database import get_db
from models import MenuItem, Order, User, UserFavorite
from datetime import datetime
import json

router = APIRouter(prefix="/api/menu", tags=["menu"])


class MenuItemCreate(BaseModel):
    cat: str
    name: str
    price: int = 0
    discount_percent: int = 0
    weight: str | None = None
    badge: str | None = None
    tags: list[str] = []
    img: str | None = None
    desc: str | None = None
    ingr: str | None = None
    is_active: bool = True


class MenuItemUpdate(BaseModel):
    cat: str | None = None
    name: str | None = None
    price: int | None = None
    discount_percent: int | None = None
    weight: str | None = None
    badge: str | None = None
    tags: list[str] | None = None
    img: str | None = None
    desc: str | None = None
    ingr: str | None = None
    is_active: bool | None = None


def _get_user(db: Session, user_id: int) -> User:
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return user


def _is_admin(user: User) -> bool:
    try:
        return bool(getattr(user.role, "name", None) == "admin")
    except Exception:
        return False


def _require_admin(db: Session, admin_id: int) -> User:
    admin = _get_user(db, admin_id)
    if not _is_admin(admin):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin only")
    return admin


def _norm_tags(tags: list[str]) -> list[str]:
    cleaned = []
    for t in tags or []:
        v = str(t or "").strip()
        if v and v not in cleaned:
            cleaned.append(v)
    return cleaned


def _tags_to_json(tags: list[str]) -> str:
    return json.dumps(_norm_tags(tags), ensure_ascii=False)


def _tags_from_json(raw: str | None) -> list[str]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            return _norm_tags([str(x) for x in parsed])
    except Exception:
        return []
    return []


def _payload(item: MenuItem) -> dict:
    return {
        "id": item.id,
        "cat": item.cat,
        "name": item.name,
        "price": item.price,
        "discount_percent": int(getattr(item, "discount_percent", 0) or 0),
        "weight": item.weight or "",
        "badge": item.badge or "",
        "tags": _tags_from_json(item.tags_json),
        "img": item.img or "",
        "desc": item.desc or "",
        "ingr": item.ingr or "",
        "is_active": bool(item.is_active),
        "updated_at": item.updated_at,
    }


@router.get("/items")
def list_items(include_inactive: bool = False, admin_id: int | None = None, db: Session = Depends(get_db)):
    if include_inactive:
        if not admin_id:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="admin_id is required")
        _require_admin(db, admin_id)
        items = db.query(MenuItem).order_by(desc(MenuItem.updated_at), desc(MenuItem.id)).all()
        return [_payload(i) for i in items]

    items = db.query(MenuItem).filter(MenuItem.is_active == True).order_by(MenuItem.cat.asc(), MenuItem.id.asc()).all()  # noqa: E712
    return [_payload(i) for i in items]


@router.get("/cats")
def list_categories(db: Session = Depends(get_db)):
    rows = db.query(MenuItem.cat).filter(MenuItem.is_active == True).distinct().all()  # noqa: E712
    cats = sorted({r[0] for r in rows if r and r[0]})
    return cats


@router.get("/recommendations")
def get_recommendations(
    request: Request,
    budget: int | None = Query(default=None, ge=1, le=100000),
    cart_ids: str = "",
    db: Session = Depends(get_db),
):
    current_user = getattr(request.state, "user", None)
    cart_item_ids = set()
    for raw_id in cart_ids.split(","):
        try:
            cart_item_ids.add(int(raw_id))
        except ValueError:
            continue

    purchase_counts: dict[int, int] = {}
    favorite_ids: set[int] = set()
    if current_user:
        favorite_ids = {
            row[0]
            for row in db.query(UserFavorite.menu_item_id)
            .filter(UserFavorite.user_id == current_user.id)
            .all()
        }
        orders = db.query(Order).filter(Order.user_id == current_user.id).all()
        for order in orders:
            try:
                order_items = json.loads(order.items_json or "[]")
            except (TypeError, ValueError):
                order_items = []
            if not isinstance(order_items, list):
                continue
            for order_item in order_items:
                if not isinstance(order_item, dict):
                    continue
                try:
                    item_id = int(order_item.get("id"))
                    quantity = max(1, int(order_item.get("qty", 1)))
                except (TypeError, ValueError):
                    continue
                purchase_counts[item_id] = purchase_counts.get(item_id, 0) + quantity

    source_ids = cart_item_ids | favorite_ids | set(purchase_counts)
    source_items = db.query(MenuItem).filter(MenuItem.id.in_(source_ids)).all() if source_ids else []
    category_scores: dict[str, float] = {}
    source_tags: set[str] = set()
    for item in source_items:
        weight = 3 if item.id in cart_item_ids else 2 if item.id in favorite_ids else 1
        category_scores[item.cat] = category_scores.get(item.cat, 0) + weight
        source_tags.update(_tags_from_json(item.tags_json))

    items = db.query(MenuItem).filter(MenuItem.is_active.is_(True)).all()
    popularity: dict[int, int] = {}
    for order in db.query(Order.items_json).all():
        try:
            order_items = json.loads(order[0] or "[]")
        except (TypeError, ValueError):
            continue
        if not isinstance(order_items, list):
            continue
        for order_item in order_items:
            if isinstance(order_item, dict):
                try:
                    item_id = int(order_item.get("id"))
                    popularity[item_id] = popularity.get(item_id, 0) + 1
                except (TypeError, ValueError):
                    continue

    ranked = []
    for item in items:
        if item.id in cart_item_ids:
            continue
        price = max(0, round(item.price * (100 - min(max(item.discount_percent or 0, 0), 90)) / 100))
        if budget is not None and price > budget:
            continue
        tags = _tags_from_json(item.tags_json)
        score = purchase_counts.get(item.id, 0) * 4
        if item.id in favorite_ids:
            score += 6
        score += category_scores.get(item.cat, 0) * 2
        score += len(source_tags.intersection(tags))
        score += popularity.get(item.id, 0) * 0.25
        if item.badge == "Хит":
            score += 0.5
        ranked.append((score, item))

    ranked.sort(key=lambda result: (result[0], result[1].id), reverse=True)
    return [_payload(item) for _, item in ranked[:6]]


@router.post("/items")
def create_item(payload: MenuItemCreate, admin_id: int, db: Session = Depends(get_db)):
    _require_admin(db, admin_id)
    cat = (payload.cat or "").strip()
    name = (payload.name or "").strip()
    if not cat or not name:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="cat and name are required")

    discount_percent = int(payload.discount_percent or 0)
    if discount_percent < 0 or discount_percent > 90:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="discount_percent must be 0..90")
    item = MenuItem(
        cat=cat,
        name=name,
        price=int(payload.price or 0),
        discount_percent=discount_percent,
        weight=(payload.weight or "").strip() or None,
        badge=(payload.badge or "").strip() or None,
        tags_json=_tags_to_json(payload.tags or []),
        img=(payload.img or "").strip() or None,
        desc=(payload.desc or "").strip() or None,
        ingr=(payload.ingr or "").strip() or None,
        is_active=bool(payload.is_active),
        updated_at=datetime.utcnow(),
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    return _payload(item)


@router.put("/items/{item_id}")
def update_item(item_id: int, payload: MenuItemUpdate, admin_id: int, db: Session = Depends(get_db)):
    _require_admin(db, admin_id)
    item = db.query(MenuItem).filter(MenuItem.id == item_id).first()
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Item not found")

    data = payload.model_dump(exclude_unset=True)
    if "cat" in data:
        item.cat = (data["cat"] or "").strip()
    if "name" in data:
        item.name = (data["name"] or "").strip()
    if "price" in data and data["price"] is not None:
        item.price = int(data["price"])
    if "discount_percent" in data and data["discount_percent"] is not None:
        discount_percent = int(data["discount_percent"])
        if discount_percent < 0 or discount_percent > 90:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="discount_percent must be 0..90")
        item.discount_percent = discount_percent
    if "weight" in data:
        item.weight = (data["weight"] or "").strip() or None
    if "badge" in data:
        item.badge = (data["badge"] or "").strip() or None
    if "tags" in data:
        item.tags_json = _tags_to_json(data["tags"] or [])
    if "img" in data:
        item.img = (data["img"] or "").strip() or None
    if "desc" in data:
        item.desc = (data["desc"] or "").strip() or None
    if "ingr" in data:
        item.ingr = (data["ingr"] or "").strip() or None
    if "is_active" in data and data["is_active"] is not None:
        item.is_active = bool(data["is_active"])

    item.updated_at = datetime.utcnow()
    db.add(item)
    db.commit()
    db.refresh(item)
    return _payload(item)


@router.delete("/items/{item_id}")
def delete_item(item_id: int, admin_id: int, db: Session = Depends(get_db)):
    _require_admin(db, admin_id)
    item = db.query(MenuItem).filter(MenuItem.id == item_id).first()
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Item not found")
    db.delete(item)
    db.commit()
    return {"ok": True}
