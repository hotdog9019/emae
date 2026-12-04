from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from database import get_db
from models import Reservation, ReservationWaitlist, Restaurant, Table, User
from schemas import ReservationCreate, ReservationResponse, ReservationUpdate
from security import get_current_user, require_admin
import json

router = APIRouter(prefix="/api/reservations", tags=["reservations"])

WAITLIST_OFFER_MINUTES = 15


class WaitlistCreate(BaseModel):
    restaurant_id: int
    date: str = Field(min_length=10, max_length=10)
    time: str = Field(min_length=5, max_length=5)
    guests: int = Field(ge=1, le=20)
    phone: str = Field(min_length=7, max_length=40)
    email: str | None = Field(default=None, max_length=254)


def _available_tables(db: Session, restaurant_id: int, date: str, time: str) -> list[Table]:
    reservations = db.query(Reservation).filter(
        Reservation.restaurant_id == restaurant_id,
        Reservation.date == date,
        Reservation.time == time,
        Reservation.is_cancelled.is_(False),
    ).all()
    occupied = {
        int(table_id)
        for reservation in reservations
        for table_id in (reservation.table_ids or [])
    }
    return [
        table
        for table in db.query(Table)
        .filter(Table.restaurant_id == restaurant_id, Table.is_blocked.is_(False))
        .order_by(Table.seats, Table.id)
        .all()
        if table.id not in occupied
    ]


def _waitlist_payload(entry: ReservationWaitlist) -> dict:
    return {
        "id": entry.id,
        "restaurant_id": entry.restaurant_id,
        "restaurant_address": entry.restaurant.address if entry.restaurant else "",
        "date": entry.date,
        "time": entry.time,
        "guests": entry.guests,
        "status": entry.status,
        "offered_table_id": entry.offered_table_id,
        "notified_at": entry.notified_at,
        "created_at": entry.created_at,
    }


def refresh_waitlist_offers(
    db: Session,
    restaurant_id: int | None = None,
    date: str | None = None,
    time: str | None = None,
) -> None:
    now = datetime.now(timezone.utc)
    query = db.query(ReservationWaitlist).filter(
        ReservationWaitlist.status.in_(("waiting", "available"))
    )
    if restaurant_id is not None:
        query = query.filter(ReservationWaitlist.restaurant_id == restaurant_id)
    if date is not None:
        query = query.filter(ReservationWaitlist.date == date)
    if time is not None:
        query = query.filter(ReservationWaitlist.time == time)
    entries = query.order_by(ReservationWaitlist.created_at, ReservationWaitlist.id).all()
    changed = False

    for entry in entries:
        if (
            entry.status == "available"
            and entry.notified_at
            and (
                entry.notified_at.replace(tzinfo=timezone.utc)
                if entry.notified_at.tzinfo is None
                else entry.notified_at
            ) <= now - timedelta(minutes=WAITLIST_OFFER_MINUTES)
        ):
            entry.status = "expired"
            entry.offered_table_id = None
            changed = True

    groups = {
        (entry.restaurant_id, entry.date, entry.time)
        for entry in entries
        if entry.status in {"waiting", "available"}
    }
    for group_restaurant_id, group_date, group_time in groups:
        tables = _available_tables(db, group_restaurant_id, group_date, group_time)
        free_table_ids = {table.id for table in tables}
        for entry in entries:
            if (
                entry.restaurant_id == group_restaurant_id
                and entry.date == group_date
                and entry.time == group_time
                and entry.status == "available"
                and entry.offered_table_id not in free_table_ids
            ):
                entry.status = "waiting"
                entry.offered_table_id = None
                entry.notified_at = None
                changed = True
        assigned = {
            entry.offered_table_id
            for entry in entries
            if entry.restaurant_id == group_restaurant_id
            and entry.date == group_date
            and entry.time == group_time
            and entry.status == "available"
            and entry.offered_table_id is not None
        }
        for entry in entries:
            if (
                entry.restaurant_id != group_restaurant_id
                or entry.date != group_date
                or entry.time != group_time
                or entry.status != "waiting"
            ):
                continue
            table = next(
                (candidate for candidate in tables if candidate.seats >= entry.guests and candidate.id not in assigned),
                None,
            )
            if table:
                entry.status = "available"
                entry.offered_table_id = table.id
                entry.notified_at = now
                assigned.add(table.id)
                changed = True

    if changed:
        db.commit()


@router.post("/waitlist")
def join_waitlist(
    payload: WaitlistCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        requested_date = datetime.strptime(payload.date, "%Y-%m-%d").date()
        datetime.strptime(payload.time, "%H:%M")
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid reservation date or time")
    if requested_date < datetime.utcnow().date():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Reservation date cannot be in the past")
    if not db.query(Restaurant).filter(Restaurant.id == payload.restaurant_id).first():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Restaurant not found")
    if any(table.seats >= payload.guests for table in _available_tables(db, payload.restaurant_id, payload.date, payload.time)):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Tables are available; create a reservation")

    existing = db.query(ReservationWaitlist).filter(
        ReservationWaitlist.user_id == current_user.id,
        ReservationWaitlist.restaurant_id == payload.restaurant_id,
        ReservationWaitlist.date == payload.date,
        ReservationWaitlist.time == payload.time,
        ReservationWaitlist.status.in_(("waiting", "available")),
    ).first()
    if existing:
        return _waitlist_payload(existing)

    entry = ReservationWaitlist(
        user_id=current_user.id,
        restaurant_id=payload.restaurant_id,
        date=payload.date,
        time=payload.time,
        guests=payload.guests,
        phone=payload.phone.strip(),
        email=(payload.email or current_user.email or "").strip() or None,
        status="waiting",
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return _waitlist_payload(entry)


@router.get("/waitlist/mine")
def list_my_waitlist(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    refresh_waitlist_offers(db)
    entries = (
        db.query(ReservationWaitlist)
        .filter(ReservationWaitlist.user_id == current_user.id)
        .order_by(ReservationWaitlist.created_at.desc(), ReservationWaitlist.id.desc())
        .all()
    )
    return [_waitlist_payload(entry) for entry in entries]


@router.delete("/waitlist/{entry_id}")
def leave_waitlist(
    entry_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    entry = db.query(ReservationWaitlist).filter(
        ReservationWaitlist.id == entry_id,
        ReservationWaitlist.user_id == current_user.id,
    ).first()
    if not entry:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Waitlist entry not found")
    if entry.status != "booked":
        entry.status = "cancelled"
        entry.offered_table_id = None
        entry.notified_at = None
        db.commit()
    return {"ok": True}


@router.post("/waitlist/{entry_id}/book")
def book_waitlist_offer(
    entry_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    refresh_waitlist_offers(db)
    entry = db.query(ReservationWaitlist).filter(
        ReservationWaitlist.id == entry_id,
        ReservationWaitlist.user_id == current_user.id,
    ).first()
    if not entry or entry.status != "available" or not entry.offered_table_id:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="No available table offer")
    available = _available_tables(db, entry.restaurant_id, entry.date, entry.time)
    offered = next((table for table in available if table.id == entry.offered_table_id and table.seats >= entry.guests), None)
    if not offered:
        entry.status = "waiting"
        entry.offered_table_id = None
        entry.notified_at = None
        db.commit()
        refresh_waitlist_offers(db, entry.restaurant_id, entry.date, entry.time)
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="The table is no longer available")

    reservation = create_reservation(
        ReservationCreate(
            email=entry.email or current_user.email or f"user_{current_user.id}@local.invalid",
            phone=entry.phone,
            date=entry.date,
            time=entry.time,
            guests=entry.guests,
            special_requests="Бронирование из листа ожидания",
            restaurant_id=entry.restaurant_id,
            table_id=offered.id,
            table_ids=[offered.id],
        ),
        user_id=current_user.id,
        current_user=current_user,
        db=db,
    )
    entry.status = "booked"
    db.commit()
    return {
        "reservation": ReservationResponse.model_validate(reservation).model_dump(mode="json"),
        "waitlist": _waitlist_payload(entry),
    }

@router.get("/availability")
def get_table_availability(
    restaurant_id: int,
    date: str,
    time: str,
    db: Session = Depends(get_db),
):
    rows = db.query(Reservation).filter(
        Reservation.restaurant_id == restaurant_id,
        Reservation.date == date,
        Reservation.time == time,
    ).all()
    occupied = {
        int(table_id)
        for reservation in rows
        if not bool(reservation.is_cancelled)
        for table_id in (reservation.table_ids or [])
    }
    return {"occupied_table_ids": sorted(occupied)}


@router.post("/", response_model=ReservationResponse)
def create_reservation(
    reservation: ReservationCreate,
    user_id: int | None = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Создать новое бронирование"""
    
    # Проверяем, существует ли пользователь
    if user_id is not None and user_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid user identity")
    user = current_user
    user_id = current_user.id
    
    # Table selection (supports PRO multi-table)
    table_ids = []
    if getattr(reservation, "table_ids", None):
        try:
            table_ids = [int(x) for x in (reservation.table_ids or []) if x is not None]
        except Exception:
            table_ids = []
    elif reservation.table_id:
        table_ids = [int(reservation.table_id)]

    # de-duplicate, keep order
    uniq = []
    for tid in table_ids:
        if tid not in uniq:
            uniq.append(tid)
    table_ids = uniq

    if len(table_ids) > 1 and not bool(getattr(user, "is_pro", False)):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="PRO требуется для бронирования нескольких столов")

    if table_ids:
        if not reservation.restaurant_id:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Нужно указать restaurant_id при выборе столов")

        # Validate tables exist and belong to restaurant
        tables = db.query(Table).filter(Table.id.in_(table_ids)).all()
        table_map = {t.id: t for t in tables}
        missing = [tid for tid in table_ids if tid not in table_map]
        if missing:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Столики не найдены: {', '.join(map(str, missing))}")
        wrong = [tid for tid in table_ids if table_map[tid].restaurant_id != reservation.restaurant_id]
        if wrong:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Неверный столик или ресторан")

        blocked = [tid for tid in table_ids if bool(getattr(table_map[tid], "is_blocked", False))]
        if blocked:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Столик временно недоступен для брони")

        # Check if any of selected tables are already reserved at this time
        existing = db.query(Reservation).filter(
            Reservation.restaurant_id == reservation.restaurant_id,
            Reservation.date == reservation.date,
            Reservation.time == reservation.time
        ).all()
        occupied = set()
        for r in existing:
            if bool(getattr(r, "is_cancelled", False)):
                continue
            for tid in (getattr(r, "table_ids", None) or []):
                try:
                    occupied.add(int(tid))
                except Exception:
                    continue
        conflict = [tid for tid in table_ids if tid in occupied]
        if conflict:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Столик уже забронирован на выбранное время")

    db_reservation = Reservation(
        user_id=user_id,
        email=reservation.email,
        phone=reservation.phone,
        date=reservation.date,
        time=reservation.time,
        guests=reservation.guests,
        special_requests=reservation.special_requests,
        restaurant_id=reservation.restaurant_id,
        table_id=(table_ids[0] if table_ids else reservation.table_id),
        table_ids_json=(json.dumps(table_ids, ensure_ascii=False) if table_ids else None),
    )
    
    db.add(db_reservation)
    db.commit()
    db.refresh(db_reservation)
    
    return db_reservation


@router.get("/{reservation_id}", response_model=ReservationResponse)
def get_reservation(
    reservation_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Получить информацию о бронировании"""
    reservation = db.query(Reservation).filter(
        Reservation.id == reservation_id
    ).first()
    
    if not reservation:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Бронирование не найдено"
        )
    is_admin = getattr(getattr(current_user, "role", None), "name", None) == "admin"
    if reservation.user_id != current_user.id and not is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot access another user's reservation")
    return reservation


@router.get("/user/{user_id}", response_model=list[ReservationResponse])
def get_user_reservations(
    user_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Получить все бронирования пользователя"""
    
    # Проверяем, существует ли пользователь
    if user_id != current_user.id and getattr(getattr(current_user, "role", None), "name", None) != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot access another user's reservations")
    
    reservations = db.query(Reservation).filter(
        Reservation.user_id == user_id
    ).all()
    
    return reservations


@router.get("/", response_model=list[ReservationResponse])
def get_all_reservations(
    current_admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Получить все бронирования"""
    reservations = db.query(Reservation).all()
    return reservations


@router.put("/{reservation_id}", response_model=ReservationResponse)
def update_reservation(
    reservation_id: int,
    reservation_update: ReservationUpdate,
    current_admin: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    """Обновить бронирование"""
    
    db_reservation = db.query(Reservation).filter(
        Reservation.id == reservation_id
    ).first()
    
    if not db_reservation:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Бронирование не найдено"
        )
    
    # Обновляем только переданные поля
    update_data = reservation_update.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(db_reservation, field, value)
    
    db.add(db_reservation)
    db.commit()
    db.refresh(db_reservation)
    if "is_cancelled" in update_data:
        refresh_waitlist_offers(db, db_reservation.restaurant_id, db_reservation.date, db_reservation.time)
    
    return db_reservation


@router.delete("/{reservation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_reservation(
    reservation_id: int,
    current_admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Удалить бронирование"""
    
    db_reservation = db.query(Reservation).filter(
        Reservation.id == reservation_id
    ).first()
    
    if not db_reservation:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Бронирование не найдено"
        )
    
    restaurant_id, reservation_date, reservation_time = (
        db_reservation.restaurant_id,
        db_reservation.date,
        db_reservation.time,
    )
    db.delete(db_reservation)
    db.commit()
    refresh_waitlist_offers(db, restaurant_id, reservation_date, reservation_time)
    
    return None


@router.post("/{reservation_id}/cancel", response_model=ReservationResponse)
def cancel_reservation(
    reservation_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    reservation = db.query(Reservation).filter(Reservation.id == reservation_id).first()
    if not reservation:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Бронирование не найдено")
    is_admin = getattr(getattr(current_user, "role", None), "name", None) == "admin"
    if reservation.user_id != current_user.id and not is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot cancel another user's reservation")
    if reservation.is_cancelled:
        return reservation
    reservation.is_cancelled = True
    db.commit()
    db.refresh(reservation)
    refresh_waitlist_offers(db, reservation.restaurant_id, reservation.date, reservation.time)
    return reservation
