"""Notifications for new marketplace messages.

* The seller is notified when a buyer sends a message; the buyer when the seller replies.
* One notification per recipient and conversation (DB unique constraint): a newer message on the same
  conversation updates it and marks it unread again, so nothing is duplicated.
* Every read and update is scoped to the recipient's own user id; the conversation link only opens a
  page that already checks who may see the conversation.
* A notification is written in a savepoint inside the message's own transaction. If writing it fails
  (for example before the notifications table exists), the message is still delivered.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.text import strip_control
from app.models.marketplace import ListingInquiry
from app.models.notification import Notification

logger = logging.getLogger("bookworm.notifications")

KIND_MESSAGE = "message"
PREVIEW_CHARS = 140
LIST_LIMIT = 30


def conversation_link(inquiry: ListingInquiry, recipient_is_seller: bool) -> str:
    where = "/seller" if recipient_is_seller else "/saved"
    return f"{where}?tab=messages&inquiry={inquiry.id}"


def _preview(text: str | None) -> str | None:
    t = strip_control(text or "", PREVIEW_CHARS + 20) or ""
    t = " ".join(t.split())
    return (t[:PREVIEW_CHARS - 1] + "…") if len(t) > PREVIEW_CHARS else (t or None)


def notify_new_message(db: Session, inquiry: ListingInquiry, *, sender_is_seller: bool, text: str) -> None:
    """Record that the other party of `inquiry` has a new message. Call before the message is committed."""
    listing = inquiry.listing
    recipient_id = inquiry.buyer_id if sender_is_seller else listing.seller_id
    actor = listing.seller if sender_is_seller else inquiry.buyer
    if recipient_id == actor.id:
        return
    title = (f"{actor.display_name} replied about “{listing.title}”" if sender_is_seller
             else f"{actor.display_name} sent you a message about “{listing.title}”")[:200]
    now = datetime.now(timezone.utc)
    try:
        with db.begin_nested():
            row = db.scalar(select(Notification).where(Notification.user_id == recipient_id,
                                                       Notification.kind == KIND_MESSAGE,
                                                       Notification.inquiry_id == inquiry.id))
            if row is None:
                row = Notification(user_id=recipient_id, kind=KIND_MESSAGE, inquiry_id=inquiry.id, created_at=now)
                db.add(row)
            row.listing_id, row.actor_id = listing.id, actor.id
            row.title, row.body = title, _preview(text)
            row.link = conversation_link(inquiry, recipient_is_seller=not sender_is_seller)
            row.read_at, row.updated_at = None, now
    except Exception:  # never lose the message because its notification couldn't be written
        logger.warning("could not record a message notification", exc_info=True,
                       extra={"data": {"inquiry_id": inquiry.id}})


def unread_count(db: Session, user_id: int) -> int:
    return db.scalar(select(func.count(Notification.id)).where(Notification.user_id == user_id,
                                                                Notification.read_at.is_(None))) or 0


def list_for(db: Session, user_id: int, limit: int = LIST_LIMIT) -> list[Notification]:
    return list(db.scalars(select(Notification).where(Notification.user_id == user_id)
                           .order_by(Notification.read_at.is_not(None), Notification.updated_at.desc())
                           .limit(limit)))


def mark_read(db: Session, user_id: int, *, ids: list[int] | None = None, inquiry_ids: list[int] | None = None,
              everything: bool = False) -> int:
    """Mark the user's own notifications read. Returns how many changed."""
    conds = [Notification.user_id == user_id, Notification.read_at.is_(None)]
    if not everything:
        if ids:
            conds.append(Notification.id.in_(ids))
        elif inquiry_ids:
            conds.append(Notification.inquiry_id.in_(inquiry_ids))
        else:
            return 0
    result = db.execute(update(Notification).where(*conds).values(read_at=datetime.now(timezone.utc)))
    db.commit()
    return result.rowcount or 0


def to_dict(n: Notification) -> dict:
    return {"id": n.id, "kind": n.kind, "title": n.title, "body": n.body, "link": n.link,
            "inquiry_id": n.inquiry_id, "listing_id": n.listing_id, "read": n.read_at is not None,
            "created_at": n.created_at, "updated_at": n.updated_at}
