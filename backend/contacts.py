from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import get_db
from models import ContactMessage, User
from security import require_admin


router = APIRouter(prefix="/api/contacts", tags=["contacts"])


class ContactMessageCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    phone: str = Field(min_length=3, max_length=40)
    message: str = Field(default="", max_length=5000)


def _payload(message: ContactMessage) -> dict:
    return {
        "id": message.id,
        "name": message.name,
        "phone": message.phone,
        "message": message.message or "",
        "read": bool(message.is_read),
        "date": message.created_at,
    }


@router.post("/")
def create_contact_message(payload: ContactMessageCreate, db: Session = Depends(get_db)):
    message = ContactMessage(
        name=payload.name.strip(),
        phone=payload.phone.strip(),
        message=payload.message.strip(),
    )
    if not message.name or not message.phone:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Name and phone are required")
    db.add(message)
    db.commit()
    db.refresh(message)
    return _payload(message)


@router.get("/admin")
def list_contact_messages(
    admin_id: int = Query(...),
    current_admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if admin_id != current_admin.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid admin identity")
    rows = db.query(ContactMessage).order_by(ContactMessage.created_at.desc(), ContactMessage.id.desc()).all()
    return [_payload(row) for row in rows]


@router.put("/admin/{message_id}/read")
def mark_contact_message_read(
    message_id: int,
    admin_id: int = Query(...),
    current_admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if admin_id != current_admin.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid admin identity")
    message = db.query(ContactMessage).filter(ContactMessage.id == message_id).first()
    if not message:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Message not found")
    message.is_read = True
    db.commit()
    db.refresh(message)
    return _payload(message)


@router.delete("/admin/{message_id}")
def delete_contact_message(
    message_id: int,
    admin_id: int = Query(...),
    current_admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if admin_id != current_admin.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid admin identity")
    message = db.query(ContactMessage).filter(ContactMessage.id == message_id).first()
    if not message:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Message not found")
    db.delete(message)
    db.commit()
    return {"ok": True}
