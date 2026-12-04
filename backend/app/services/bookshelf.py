"""Reading a user's bookshelf and changing it: shared by the bookshelf API and the assistant.

Callers pass the user id they took from the authenticated session; nothing here trusts an id that came
from a request body or a model. Functions that change data leave the commit to the caller, so a caller
can report success only after the commit has really happened."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models.book import Book
from app.models.reading import BookshelfEntry
from app.models.social import INTERACTION_WEIGHTS, UserBookInteraction

STATUSES = ("want_to_read", "reading", "read", "abandoned")
STATUS_LABELS = {"want_to_read": "Want to read", "reading": "Currently reading", "read": "Read",
                 "abandoned": "Did not finish"}
# Display order: what you're in the middle of first.
STATUS_ORDER = {"reading": 0, "want_to_read": 1, "read": 2, "abandoned": 3}
_SIGNAL = {"want_to_read": "shelf_want", "reading": "shelf_reading", "read": "shelf_read",
           "abandoned": "shelf_abandoned"}


def sync_shelf_signal(db: Session, user_id: int, book_id: int, status: str | None) -> None:
    """Keep the recommender's shelf signal for this book equal to its shelf status (or remove it)."""
    db.execute(delete(UserBookInteraction).where(
        UserBookInteraction.user_id == user_id, UserBookInteraction.book_id == book_id,
        UserBookInteraction.type.like("shelf_%")))
    if status:
        typ = _SIGNAL[status]
        db.add(UserBookInteraction(user_id=user_id, book_id=book_id, type=typ, weight=INTERACTION_WEIGHTS[typ]))


def apply_status(entry: BookshelfEntry, book: Book, status: str) -> None:
    """Set the status and the dates/progress that go with it."""
    today = datetime.now(timezone.utc).date()
    entry.status = status
    if status == "reading" and not entry.started_on:
        entry.started_on = today
    if status == "read":
        entry.finished_on = entry.finished_on or today
        if book.page_count:
            entry.pages_read = book.page_count


def find_entry(db: Session, user_id: int, book_id: int) -> BookshelfEntry | None:
    return db.scalar(select(BookshelfEntry).where(BookshelfEntry.user_id == user_id, BookshelfEntry.book_id == book_id))


def shelve(db: Session, user_id: int, book: Book, status: str) -> tuple[BookshelfEntry, str | None]:
    """Put `book` on the shelf with `status`, or move it there. Returns (entry, previous status or None)."""
    if status not in STATUSES:
        raise ValueError(f"unknown shelf status {status!r}")
    entry = find_entry(db, user_id, book.id)
    previous = entry.status if entry else None
    if entry is None:
        entry = BookshelfEntry(user_id=user_id, book_id=book.id, status=status)
        db.add(entry)
    apply_status(entry, book, status)
    sync_shelf_signal(db, user_id, book.id, status)
    return entry, previous


def unshelve(db: Session, entry: BookshelfEntry) -> None:
    sync_shelf_signal(db, entry.user_id, entry.book_id, None)
    db.delete(entry)


def list_entries(db: Session, user_id: int, *, status: str | None = None, language: str | None = None,
                 recent: bool = False, limit: int | None = None) -> list[BookshelfEntry]:
    """The user's entries: newest additions first when `recent`, otherwise grouped by status, latest activity first."""
    q = select(BookshelfEntry).where(BookshelfEntry.user_id == user_id)
    if status:
        q = q.where(BookshelfEntry.status == status)
    if language:
        q = q.join(Book, Book.id == BookshelfEntry.book_id).where(Book.language == language)
    q = q.order_by(BookshelfEntry.created_at.desc() if recent else BookshelfEntry.updated_at.desc(), BookshelfEntry.id.desc())
    if limit and recent:
        q = q.limit(limit)
    entries = list(db.scalars(q).unique())
    if not recent:
        entries.sort(key=lambda e: STATUS_ORDER.get(e.status, 9))  # stable: keeps latest-first inside each status
    return entries[:limit] if limit else entries


def status_counts(db: Session, user_id: int, *, language: str | None = None) -> dict[str, int]:
    q = select(BookshelfEntry.status, func.count(BookshelfEntry.id)).where(BookshelfEntry.user_id == user_id)
    if language:
        q = q.join(Book, Book.id == BookshelfEntry.book_id).where(Book.language == language)
    return {s: n for s, n in db.execute(q.group_by(BookshelfEntry.status)).all()}
