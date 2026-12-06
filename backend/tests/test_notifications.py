"""Message notifications for buyers and sellers: delivery, unread counts, dedupe and privacy."""

from tests.test_marketplace import LISTING


def _listing(seller, **kw) -> int:
    r = seller.post("/api/marketplace/listings", json={**LISTING, "price_amount": 180 + len(kw), **kw})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _unread(c) -> int:
    return c.get("/api/notifications/unread-count").json()["unread"]


def test_seller_is_notified_of_a_buyer_message_and_buyer_of_the_reply(user_client, other_client):
    seller, s_info = user_client
    buyer, b_info = other_client
    lid = _listing(seller, condition="very_good")
    assert _unread(seller) == 0 and _unread(buyer) == 0

    iid = buyer.post(f"/api/marketplace/listings/{lid}/inquiries", json={"message": "Is this still available?"}).json()["id"]
    assert _unread(seller) == 1 and _unread(buyer) == 0, "the sender is not notified of their own message"
    item = seller.get("/api/notifications").json()["items"][0]
    assert item["inquiry_id"] == iid and not item["read"] and "Mallory" in item["title"]
    assert item["body"] == "Is this still available?"
    assert item["link"] == f"/seller?tab=messages&inquiry={iid}"

    seller.post(f"/api/marketplace/inquiries/{iid}/reply", json={"reply": "Yes, pickup near Park Street."})
    assert _unread(buyer) == 1
    b_item = buyer.get("/api/notifications").json()["items"][0]
    assert b_item["link"] == f"/saved?tab=messages&inquiry={iid}" and "Alice" in b_item["title"]


def test_repeated_messages_do_not_duplicate_and_mark_unread_again(user_client, other_client):
    seller, _ = user_client
    buyer, _ = other_client
    lid = _listing(seller, condition="like_new")
    iid = buyer.post(f"/api/marketplace/listings/{lid}/inquiries", json={"message": "Hello, still for sale?"}).json()["id"]
    seller.post(f"/api/marketplace/inquiries/{iid}/reply", json={"reply": "Yes."})
    assert buyer.post("/api/notifications/read", json={"inquiry_ids": [iid]}).json()["unread"] == 0
    seller.post(f"/api/marketplace/inquiries/{iid}/reply", json={"reply": "Also, I can deliver."})
    items = [n for n in buyer.get("/api/notifications").json()["items"] if n["inquiry_id"] == iid]
    assert len(items) == 1 and not items[0]["read"] and items[0]["body"] == "Also, I can deliver."


def test_read_status_one_and_all(user_client, other_client):
    seller, _ = user_client
    buyer, _ = other_client
    lid1, lid2 = _listing(seller, condition="acceptable"), _listing(seller, condition="poor")
    for lid in (lid1, lid2):
        buyer.post(f"/api/marketplace/listings/{lid}/inquiries", json={"message": "Interested in this copy."})
    assert _unread(seller) == 2
    first = seller.get("/api/notifications").json()["items"][0]["id"]
    assert seller.post(f"/api/notifications/{first}/read").json()["unread"] == 1
    assert seller.post("/api/notifications/read", json={"all": True}).json()["unread"] == 0
    assert all(n["read"] for n in seller.get("/api/notifications").json()["items"])


def test_users_only_see_and_change_their_own_notifications(user_client, other_client, client):
    seller, _ = user_client
    buyer, _ = other_client
    lid = _listing(seller, condition="good", location_city="Pune")
    buyer.post(f"/api/marketplace/listings/{lid}/inquiries", json={"message": "Can you hold it for me?"})
    mine = seller.get("/api/notifications").json()["items"][0]
    assert all(n["id"] != mine["id"] for n in buyer.get("/api/notifications").json()["items"])
    assert buyer.post(f"/api/notifications/{mine['id']}/read").status_code == 404
    buyer.post("/api/notifications/read", json={"ids": [mine["id"]], "inquiry_ids": [mine["inquiry_id"]]})
    assert seller.get("/api/notifications").json()["items"][0]["read"] is False, "another user can't mark it read"
    assert client.get("/api/notifications").status_code == 401
    assert client.get("/api/notifications/unread-count").status_code == 401


def test_close_option_is_gone_and_replying_keeps_the_conversation_open(user_client, other_client):
    seller, _ = user_client
    buyer, _ = other_client
    lid = _listing(seller, condition="good", location_city="Delhi")
    iid = buyer.post(f"/api/marketplace/listings/{lid}/inquiries", json={"message": "Would you take 150?"}).json()["id"]
    r = seller.post(f"/api/marketplace/inquiries/{iid}/reply", json={"reply": "Sure.", "close": True})
    assert r.status_code == 200 and r.json()["status"] == "answered", "an old client's close flag is ignored"
    r = seller.post(f"/api/marketplace/inquiries/{iid}/reply", json={"reply": "Sure, see you Sunday."})
    assert r.status_code == 200 and r.json()["seller_reply"] == "Sure, see you Sunday."


def test_message_is_delivered_even_if_its_notification_cannot_be_written(user_client, other_client, monkeypatch):
    from app.models.notification import Notification

    seller, _ = user_client
    buyer, _ = other_client
    lid = _listing(seller, condition="very_good", location_city="Mumbai")

    def broken(*a, **k):
        raise RuntimeError("notifications table missing")

    monkeypatch.setattr(Notification, "__init__", broken)
    r = buyer.post(f"/api/marketplace/listings/{lid}/inquiries", json={"message": "Still available please?"})
    assert r.status_code == 201
    assert any(i["id"] == r.json()["id"] for i in buyer.get("/api/marketplace/inquiries?role=buyer").json())
