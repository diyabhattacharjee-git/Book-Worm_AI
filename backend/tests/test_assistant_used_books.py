"""Assistant conversations about used books and multi-book shelf requests (the cases readers reported)."""

import pytest

from app.agents import assistant, llm
from tests.test_assistant_shelf import say, shelf_of


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    from app.services import catalogue

    monkeypatch.setattr(catalogue, "gb_search", lambda *a, **k: [])
    monkeypatch.setattr(catalogue, "ol_search", lambda *a, **k: [])
    llm.reset_state()
    yield
    llm.reset_state()


def deals_payload(reply) -> dict:
    return next(p["data"] for p in reply["payloads"] if p["type"] == "deals")


@pytest.mark.parametrize("message", ["can you recommend some used book", "whats in the used book listings?",
                                     "is used book available in used book listing?"])
def test_asking_what_is_listed_shows_the_listings(client, message):
    reply = say(client, message)["reply"]
    assert reply["tool"] == "find_used_copy" and reply["routed_by"] == "rules"
    data = deals_payload(reply)
    assert data["mode"] == "browse" and data["deals"], "available listings are shown, not 'nothing found'"
    assert "No available second-hand listings for" not in reply["text"]


def test_misspelt_title_in_a_listing_question_finds_it(user_client):
    c, _ = user_client
    r = c.post("/api/marketplace/listings", json={"title": "Chokher Bali", "author": "Rabindranath Tagore",
               "condition": "like_new", "price_amount": 90, "currency": "INR", "delivery": "pickup",
               "location_city": "Kolkata", "description": "Bengali edition in very clean condition."})
    assert r.status_code in (201, 409), r.text
    reply = say(c, "is choker bali available in used book listing?")["reply"]
    assert deals_payload(reply)["deals"][0]["listing"]["title"] == "Chokher Bali"


def test_a_bare_title_after_a_used_book_answer_continues_the_search(client):
    first = say(client, "whats in the used book listings?")
    follow = client.post("/api/assistant/chat", json={"message": "Atomic Habits", "context": first["context"]}).json()
    assert follow["reply"]["tool"] == "find_used_copy"
    assert deals_payload(follow["reply"])["mode"] == "specific"


def test_questions_after_a_used_book_answer_still_go_to_the_model():
    ctx = {"last_tool": "find_used_copy"}
    assert not assistant._continues_used_search("why that one?", ctx)
    assert not assistant._continues_used_search("thanks", ctx)
    assert not assistant._continues_used_search("Atomic Habits", {})
    assert assistant._continues_used_search("chokher bali", ctx)


def test_the_model_is_told_it_cannot_see_listings():
    assert "never say whether a used copy is or isn't available" in assistant.CHAT_SYSTEM
    assert "find_used_copy" in assistant.STREAM_SYSTEM


def test_client_context_keeps_only_known_tool_names():
    from app.api.assistant import _clean_context

    assert _clean_context({"last_tool": "find_used_copy"})["last_tool"] == "find_used_copy"
    assert "last_tool" not in _clean_context({"last_tool": "drop_tables"})


def test_several_books_are_added_in_one_message(user_client):
    c, _ = user_client
    r = say(c, "add Atomic Habits, Deep Work and Dune")
    assert r["reply"]["tool"] == "save_to_wishlist" and r["reply"]["routed_by"] == "rules"
    assert {"Atomic Habits", "Deep Work", "Dune"} <= set(shelf_of(c))


def test_add_without_naming_the_shelf_and_with_also(user_client):
    c, _ = user_client
    r = say(c, "add The Alchemist and Clean Code also")
    assert {"The Alchemist", "Clean Code"} <= set(shelf_of(c)), r["reply"]["text"]


def test_a_title_containing_and_is_kept_whole(user_client):
    c, _ = user_client
    say(c, "add Pride and Prejudice")
    assert "Pride and Prejudice" in shelf_of(c)


def test_books_that_cannot_be_found_are_reported_not_invented(user_client):
    c, _ = user_client
    r = say(c, "add Dune and Qwzxv Nonexistent Title")
    assert "Dune" in shelf_of(c)
    assert "couldn't find" in r["reply"]["text"] and "Qwzxv" in r["reply"]["text"]
    assert not any("Qwzxv" in t for t in shelf_of(c))


def test_multi_add_needs_no_model(user_client, monkeypatch):
    c, _ = user_client

    def boom(*a, **k):
        raise AssertionError("the model must not be needed to add books")

    monkeypatch.setattr(llm, "complete", boom)
    monkeypatch.setattr(llm, "stream", boom)
    r = c.post("/api/assistant/chat/stream", json={"message": "add Deep Work and Atomic Habits also"})
    assert r.status_code == 200 and "event: done" in r.text
