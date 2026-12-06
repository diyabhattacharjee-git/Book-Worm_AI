"""The listing search coordinator.

BookWorm's own community marketplace is the only source of second-hand listings: no external shop or
marketplace is queried, so every price and comparison comes from listings people posted here."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.base import as_utc
from app.db.session import SessionLocal
from app.core.text import normalize_title, similarity
from app.integrations.http import ProviderError
from app.marketplace.types import NormalizedListing
from app.models.marketplace import MarketplaceListing, MarketplaceProvider
from app.services.listings import search_community, seller_sales
from app.services.uploads import public_url

logger = logging.getLogger("bookworm.marketplace.providers")

STATUS_WRITE_INTERVAL_SECONDS = 300.0
_last_success_write: dict[str, float] = {}


@dataclass
class SearchRequest:
    title: str | None = None
    author: str | None = None
    isbn: str | None = None
    isbns: list[str] = field(default_factory=list)
    book_id: int | None = None
    max_price: float | None = None
    currency: str = "INR"
    min_condition: str | None = None
    location: str | None = None
    delivery: str = "any"
    browse: bool = False  # no particular book: everything active (optionally by `author`)
    extra_titles: list[str] = field(default_factory=list)  # alternative wordings planned by the search agent
    extra_authors: list[str] = field(default_factory=list)
    fuzzy: bool = True  # fall back to close title matches when the exact queries find nothing

    @property
    def text(self) -> str:
        return " ".join(p for p in (self.title, self.author) if p) or (self.isbn or "")


@dataclass
class ProviderResult:
    provider: str
    label: str
    ok: bool
    listings: list[NormalizedListing] = field(default_factory=list)
    error: str | None = None
    skipped: str | None = None
    duration_ms: int = 0
    fetched_at: datetime | None = None


def community_to_normalized(lst: MarketplaceListing, sales: dict[int, int], now: datetime) -> NormalizedListing:
    ship_known = lst.delivery == "pickup" or lst.shipping_cost is not None
    return NormalizedListing(
        uid=f"community:{lst.id}", provider="community", provider_label="BookWorm community", is_external=False,
        is_sample=lst.is_sample, external_id=str(lst.id), title=lst.title, author=lst.author, isbn=lst.isbn,
        edition_text=lst.edition_text, published_year=lst.published_year, condition=lst.condition,
        condition_raw=lst.condition, price=float(lst.price_amount), currency=lst.currency,
        shipping_cost=0.0 if lst.delivery == "pickup" else (float(lst.shipping_cost) if lst.shipping_cost is not None else None),
        shipping_known=ship_known, delivery=lst.delivery,
        location=lst.location_city if lst.location_public else None, country="IN",
        seller_name=lst.seller.display_name, seller_id=lst.seller_id,
        seller_completed_sales=sales.get(lst.seller_id, 0),
        image_url=public_url(lst.images[0].path) if lst.images else (lst.book.cover_url if lst.book else None),
        image_count=len(lst.images), description=lst.description, url=f"/marketplace/listings/{lst.id}",
        status=lst.status, listed_at=as_utc(lst.updated_at), fetched_at=now, book_id=lst.book_id,
    )


BROWSE_LIMIT = 200
FUZZY_SCAN_LIMIT = 500
FUZZY_MIN_SIMILARITY = 0.8


def _fuzzy_title_matches(db: Session, title: str) -> list[MarketplaceListing]:
    """Active listings whose title is close to `title` (catches misspellings such as "choker bali")."""
    want = normalize_title(title)
    if len(want) < 3:
        return []
    rows, _ = search_community(db, limit=FUZZY_SCAN_LIMIT)
    return [lst for lst in rows if similarity(title, lst.title) >= FUZZY_MIN_SIMILARITY
            or (len(want) >= 5 and want in lst.normalized_title)]


def search_community_provider(db: Session, req: SearchRequest) -> list[NormalizedListing]:
    found: dict[int, MarketplaceListing] = {}
    if req.browse:
        for author in [req.author, *req.extra_authors] if (req.author or req.extra_authors) else [None]:
            for lst in search_community(db, q=author, limit=BROWSE_LIMIT)[0]:
                found[lst.id] = lst
    for isbn in ([req.isbn] if req.isbn else []) + [i for i in req.isbns if i != req.isbn]:
        for lst in search_community(db, isbn=isbn, limit=100)[0]:
            found[lst.id] = lst
    if req.book_id:
        for lst in search_community(db, book_id=req.book_id, limit=100)[0]:
            found[lst.id] = lst
    if not req.browse:
        for title in dict.fromkeys(t for t in [req.title, *req.extra_titles] if t):
            for lst in search_community(db, q=title, limit=100)[0]:
                found[lst.id] = lst
        for author in dict.fromkeys(a for a in req.extra_authors if a):
            for lst in search_community(db, q=author, limit=100)[0]:
                found[lst.id] = lst
        if not found and req.fuzzy:
            for title in dict.fromkeys(t for t in [req.title, *req.extra_titles] if t):
                for lst in _fuzzy_title_matches(db, title):
                    found[lst.id] = lst
    now = datetime.now(timezone.utc)
    sales = seller_sales(db, list({lst.seller_id for lst in found.values()}))
    return [community_to_normalized(lst, sales, now) for lst in found.values()]


PROVIDERS = {
    "community": ("BookWorm community", search_community_provider),
}


def _record_status(key: str, ok: bool, error: str | None) -> None:
    # Successes are only telemetry for the admin page, so one write every few minutes is plenty.
    now_ts = time.monotonic()
    if ok and now_ts - _last_success_write.get(key, -STATUS_WRITE_INTERVAL_SECONDS) < STATUS_WRITE_INTERVAL_SECONDS:
        return
    if ok:
        _last_success_write[key] = now_ts
    try:
        with SessionLocal() as db:
            row = db.scalar(select(MarketplaceProvider).where(MarketplaceProvider.key == key))
            if row is None:
                return
            now = datetime.now(timezone.utc)
            if ok:
                row.last_success_at = now
            else:
                row.last_error, row.last_error_at = (error or "error")[:300], now
            db.commit()
    except Exception:
        logger.warning("could not record provider status", exc_info=True)


def search_all(req: SearchRequest) -> list[ProviderResult]:
    """Search every provider (today only the community marketplace); a failure becomes an error result."""
    results: list[ProviderResult] = []
    for key, (label, search) in PROVIDERS.items():
        started = time.perf_counter()
        try:
            with SessionLocal() as db:
                items = search(db, req)
            res = ProviderResult(key, label, ok=True, listings=items, fetched_at=datetime.now(timezone.utc))
            _record_status(key, True, None)
        except ProviderError as exc:
            res = ProviderResult(key, label, ok=False, error=exc.message)
            _record_status(key, False, exc.message)
        except Exception as exc:
            logger.exception("provider crashed", extra={"data": {"provider": key}})
            res = ProviderResult(key, label, ok=False, error="unexpected error")
            _record_status(key, False, type(exc).__name__)
        res.duration_ms = int((time.perf_counter() - started) * 1000)
        results.append(res)
    return results


def providers_status(db: Session) -> list[dict]:
    rows = {r.key: r for r in db.scalars(select(MarketplaceProvider).where(MarketplaceProvider.key.in_(list(PROVIDERS))))}
    out = []
    for key, (label, _) in PROVIDERS.items():
        row = rows.get(key)
        out.append({"key": key, "name": label, "is_external": False, "available": True, "reason": None,
                    "last_success_at": row.last_success_at if row else None,
                    "last_error": row.last_error if row else None,
                    "last_error_at": row.last_error_at if row else None})
    return out
