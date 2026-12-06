"""The signed-in reader's own notifications."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.errors import not_found
from app.db.session import get_db
from app.models.notification import Notification
from app.models.user import User
from app.security.deps import get_current_user
from app.services import notifications as svc

router = APIRouter(prefix="/notifications", tags=["notifications"])


class MarkReadIn(BaseModel):
    ids: list[int] = Field(default_factory=list, max_length=100)
    inquiry_ids: list[int] = Field(default_factory=list, max_length=100)
    all: bool = False


@router.get("")
def list_notifications(limit: int = Query(default=svc.LIST_LIMIT, ge=1, le=50), user: User = Depends(get_current_user),
                       db: Session = Depends(get_db)):
    return {"items": [svc.to_dict(n) for n in svc.list_for(db, user.id, limit)], "unread": svc.unread_count(db, user.id)}


@router.get("/unread-count")
def unread(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return {"unread": svc.unread_count(db, user.id)}


@router.post("/{notification_id}/read")
def read_one(notification_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    n = db.get(Notification, notification_id)
    if n is None or n.user_id != user.id:  # someone else's notification looks the same as a missing one
        raise not_found("Notification")
    svc.mark_read(db, user.id, ids=[notification_id])
    return {"unread": svc.unread_count(db, user.id)}


@router.post("/read")
def read_many(body: MarkReadIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Mark notifications read by id, by conversation (when the reader opens it), or all of them."""
    svc.mark_read(db, user.id, ids=body.ids, inquiry_ids=body.inquiry_ids, everything=body.all)
    return {"unread": svc.unread_count(db, user.id)}
