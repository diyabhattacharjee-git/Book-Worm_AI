"""eBay Marketplace Account Deletion notifications.

eBay requires every application with a production keyset to either accept these
notifications or claim an exemption. BookWorm caches eBay listings (with the
seller's username) for price comparables, so it accepts them:

* GET  ?challenge_code=...  -> {"challengeResponse": sha256(code + token + endpoint)}
* POST notification         -> 204, and that seller's cached listings are deleted.

Configure EBAY_VERIFICATION_TOKEN and EBAY_DELETION_ENDPOINT (the exact public URL
registered in the eBay developer portal). See docs/DEPLOYMENT.md.
"""

from __future__ import annotations

import hashlib
import logging

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.logging import log_event
from app.db.session import get_db
from app.models.marketplace import CachedExternalListing

logger = logging.getLogger("bookworm.ebay")

router = APIRouter(prefix="/ebay", tags=["ebay"], include_in_schema=False)


def challenge_response(code: str, token: str, endpoint: str) -> str:
    return hashlib.sha256((code + token + endpoint).encode("utf-8")).hexdigest()


@router.get("/account-deletion")
def deletion_challenge(challenge_code: str = ""):
    s = get_settings()
    if not s.ebay_deletion_configured:
        return JSONResponse(status_code=404, content={"detail": "Not found"})
    if not challenge_code:
        return JSONResponse(status_code=400, content={"detail": "challenge_code is required"})
    return {"challengeResponse": challenge_response(challenge_code, s.ebay_verification_token,
                                                     s.ebay_deletion_endpoint)}


@router.post("/account-deletion", status_code=204)
async def deletion_notification(request: Request, db: Session = Depends(get_db)):
    if not get_settings().ebay_deletion_configured:
        return JSONResponse(status_code=404, content={"detail": "Not found"})
    try:
        body = await request.json()
        data = (body.get("notification") or {}).get("data") or {}
    except (ValueError, AttributeError):
        data = {}
    names = {str(v) for v in (data.get("username"), data.get("userId")) if v}
    removed = 0
    if names:
        rows = db.execute(select(CachedExternalListing.id, CachedExternalListing.payload)
                          .where(CachedExternalListing.provider == "ebay")).all()
        ids = [i for i, p in rows if isinstance(p, dict) and p.get("seller_name") in names]
        if ids:
            removed = db.execute(delete(CachedExternalListing).where(CachedExternalListing.id.in_(ids))).rowcount
            db.commit()
    # Acknowledge every notification (eBay re-sends unacknowledged ones); log no personal data.
    log_event(logger, "ebay account deletion processed", removed_listings=removed)
    return Response(status_code=204)
