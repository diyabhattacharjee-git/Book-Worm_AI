"""BookWorm's community marketplace is the only marketplace: no eBay or other external shop remains."""

import importlib.util
import pathlib

from app.core.config import get_settings
from app.main import app
from app.marketplace import providers

APP_DIR = pathlib.Path(__file__).resolve().parents[1] / "app"
# Marketplaces BookWorm must not integrate (product rule). Book-metadata sources are fine.
FORBIDDEN = ("ebay", "amazon", "flipkart", "bookchor", "secondsale", "bookshelf.in", "olx", "quikr")


def test_ebay_modules_are_gone():
    for mod in ("app.integrations.ebay", "app.integrations.ebay_seller", "app.api.ebay", "app.models.ebay"):
        assert importlib.util.find_spec(mod) is None, mod


def test_no_route_mentions_an_external_marketplace():
    paths = [getattr(r, "path", "") for r in app.routes]
    assert not [p for p in paths if any(name in p.lower() for name in FORBIDDEN)]


def test_old_ebay_endpoints_return_404(client):
    for path in ("/api/ebay/status", "/api/ebay/used-books", "/api/ebay/connect", "/api/ebay/market-check"):
        assert client.get(path).status_code == 404, path
    assert client.post("/api/ebay/account-deletion", json={}).status_code == 404


def test_settings_have_no_marketplace_credentials():
    names = set(type(get_settings()).model_fields)
    assert not [n for n in names if any(f in n.lower() for f in FORBIDDEN)]


def test_backend_source_never_calls_an_external_marketplace():
    hits = []
    for path in APP_DIR.rglob("*.py"):
        text = path.read_text(encoding="utf-8").lower()
        hits += [f"{path.name}: {name}" for name in FORBIDDEN if name in text]
    assert not hits, hits


def test_only_the_community_provider_is_registered(client):
    assert list(providers.PROVIDERS) == ["community"]
    status = client.get("/api/marketplace/providers/status").json()["providers"]
    assert [p["key"] for p in status] == ["community"] and not status[0]["is_external"]


def test_used_search_returns_only_community_listings(client):
    # An old client may still send include_external; it is ignored rather than rejected.
    body = client.post("/api/marketplace/search-used-books",
                       json={"query": "used copy of Atomic Habits", "include_external": True}).json()
    assert body["status"] == "ok"
    assert [p["provider"] for p in body["providers"]] == ["community"]
    listings = [d["listing"] for d in body["deals"]]
    assert listings and all(item["provider"] == "community" and not item["is_external"] for item in listings)
    assert all(item["url"].startswith("/marketplace/listings/") for item in listings)


def test_fair_price_uses_only_community_comparables(client):
    body = client.post("/api/marketplace/estimate-price", json={"isbn": "9780735211292", "condition": "good"}).json()
    assert [p["provider"] for p in body["providers"]] == ["community"]
    assert body["estimate"]["status"] == "ok" and body["estimate"]["n_comparables"] >= 3


def test_fair_price_reports_insufficient_data_instead_of_guessing(client):
    # A real ISBN with no community listings in the test database: no comparables, so no price.
    body = client.post("/api/marketplace/estimate-price",
                       json={"title": "A Book Nobody Listed", "isbn": "9780141439518", "condition": "good"}).json()
    est = body["estimate"]
    assert est["status"] == "insufficient_data"
    assert est["low"] is None and est["high"] is None and est["n_comparables"] < 3


def test_book_offers_never_include_marketplace_sellers(client, db):
    from tests.conftest import book_id_by_title

    book_id = book_id_by_title(db, "Atomic Habits")
    offers = client.get(f"/api/books/{book_id}/offers").json()
    assert all(o["source"] == "Google Play Books" for o in offers["offers"])
