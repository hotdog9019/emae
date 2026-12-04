from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session
from database import get_db
from models import Reservation, User
from schemas import ReservationCreate, ReservationResponse, ReservationUpdate
from models import Table
from security import get_current_user, require_admin
import json

router = APIRouter(prefix="/api/reservations", tags=["reservations"])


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
    
    db.delete(db_reservation)
    db.commit()
    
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
    return reservation
