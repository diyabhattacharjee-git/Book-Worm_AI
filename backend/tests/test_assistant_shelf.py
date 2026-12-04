"""The assistant reads and changes the logged-in reader's real bookshelf, and only theirs."""

import json

import pytest
from sqlalchemy import delete, select

from app.agents import assistant, llm, shelf
from app.integrations.metadata import BookMetadata
from app.models.reading import BookshelfEntry
from app.services.catalogue import upsert_book
from tests.conftest import book_id_by_title


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    """No model and no live lookups unless a test sets one up."""
    from app.services import catalogue

    monkeypatch.setattr(catalogue, "gb_search", lambda *a, **k: [])
    monkeypatch.setattr(catalogue, "ol_search", lambda *a, **k: [])
    llm.reset_state()
    yield
    llm.reset_state()


def say(c, message, cid=None):
    r = c.post("/api/assistant/chat", json={"message": message, "conversation_id": cid})
    assert r.status_code == 200, r.text
    return r.json()


def shelf_of(c) -> dict[str, str]:
    return {i["book"]["title"]: i["status"] for i in c.get("/api/bookshelf").json()["items"]}


def card_titles(reply) -> list[str]:
    return [i["book"]["title"] for p in reply["payloads"] if p["type"] == "books" for i in p["items"]]


def put(c, db, title, status="want_to_read"):
    assert c.post("/api/bookshelf", json={"book_id": book_id_by_title(db, title), "status": status}).status_code == 201


def test_lists_the_real_shelf_with_every_status(user_client, db):
    c, _ = user_client
    put(c, db, "Dune", "reading")
    put(c, db, "The Alchemist", "want_to_read")
    put(c, db, "Deep Work", "read")
    r = say(c, "What books are currently in my bookshelf?")
    reply = r["reply"]
    assert reply["tool"] == "show_shelf" and reply["routed_by"] == "rules"
    assert sorted(card_titles(reply)) == ["Deep Work", "Dune", "The Alchemist"]
    assert card_titles(reply)[0] == "Dune", "what you're reading comes first"
    assert "3 books" in reply["text"]
    statuses = {i["book"]["title"]: i["why"] for i in reply["payloads"][0]["items"]}
    assert statuses == {"Dune": "Currently reading", "The Alchemist": "Want to read", "Deep Work": "Read"}


def test_an_empty_shelf_is_reported_honestly(user_client):
    c, _ = user_client
    reply = say(c, "show my bookshelf")["reply"]
    assert "empty" in reply["text"] and reply["payloads"] == []


def test_counts_and_status_filters(user_client, db):
    c, _ = user_client
    put(c, db, "Dune", "reading")
    put(c, db, "The Alchemist")
    put(c, db, "Deep Work")
    assert "You have 3 books" in say(c, "How many books are on my shelf?")["reply"]["text"]
    reading = say(c, "What am I currently reading?")["reply"]
    assert card_titles(reading) == ["Dune"]
    wishlist = say(c, "Show me my wishlist")["reply"]
    assert sorted(card_titles(wishlist)) == ["Deep Work", "The Alchemist"]


def test_language_filter_uses_the_books_language(user_client, db):
    c, _ = user_client
    hindi = upsert_book(db, BookMetadata(title="गोदान", source="google_books", source_id="test-godaan-hi",
                                         authors=["प्रेमचंद"], language="hi"))
    db.commit()
    assert c.post("/api/bookshelf", json={"book_id": hindi.id, "status": "want_to_read"}).status_code == 201
    put(c, db, "Dune")
    reply = say(c, "Which Hindi books are on my shelf?")["reply"]
    assert card_titles(reply) == ["गोदान"]
    assert "1 Hindi book" in say(c, "How many Hindi books do I have?")["reply"]["text"]


def test_recently_added(user_client, db):
    c, _ = user_client
    for title in ("Dune", "The Alchemist", "Deep Work"):
        put(c, db, title)
    reply = say(c, "books I added recently")["reply"]
    assert card_titles(reply)[0] == "Deep Work"


def test_do_i_have_a_book_and_this_book(user_client, db):
    c, _ = user_client
    put(c, db, "Dune", "read")
    yes = say(c, "Do I have Dune on my shelf?")
    assert yes["reply"]["text"].startswith("Yes") and "Read" in yes["reply"]["text"]
    no = say(c, "Is The Alchemist on my bookshelf?", yes["conversation_id"])
    assert no["reply"]["text"].startswith("No") and "add it" in no["reply"]["text"]
    # "this" now means The Alchemist, the book just discussed
    again = say(c, "Do I already own this?", yes["conversation_id"])
    assert "The Alchemist" in again["reply"]["text"] and again["reply"]["text"].startswith("No")
    added = say(c, "add it to my bookshelf", yes["conversation_id"])
    assert "saved" in added["reply"]["text"] and shelf_of(c)["The Alchemist"] == "want_to_read"


def test_add_by_name_from_the_catalogue_and_duplicates(user_client):
    c, _ = user_client
    first = say(c, "Add Atomic Habits to my bookshelf")["reply"]
    assert first["tool"] == "save_to_wishlist" and "saved" in first["text"] and "Atomic Habits" in first["text"]
    assert shelf_of(c) == {"Atomic Habits": "want_to_read"}
    again = say(c, "Add Atomic Habits to my bookshelf")["reply"]
    assert "already on your bookshelf" in again["text"]
    assert shelf_of(c) == {"Atomic Habits": "want_to_read"}
    moved = say(c, "add Atomic Habits to my currently reading shelf")["reply"]
    assert "moved it from Want to read to Currently reading" in moved["text"]
    assert shelf_of(c) == {"Atomic Habits": "reading"}


def test_add_by_name_looks_the_book_up_when_the_catalogue_lacks_it(user_client, monkeypatch):
    from app.services import catalogue

    c, _ = user_client
    monkeypatch.setattr(catalogue, "gb_search", lambda q, db=None, limit=10: [
        BookMetadata(title="Godaan", source="google_books", source_id="vol-godaan-test", authors=["Munshi Premchand"],
                     language="hi")] if "Godaan" in q else [])
    reply = say(c, "Add Godaan by Premchand to my bookshelf")["reply"]
    assert "saved" in reply["text"] and shelf_of(c) == {"Godaan": "want_to_read"}


def test_a_book_nobody_knows_is_not_added(user_client):
    c, _ = user_client
    reply = say(c, "Add Zyxwv The Unfindable Tome to my bookshelf")["reply"]
    assert "couldn't find" in reply["text"] and shelf_of(c) == {}


def test_ambiguous_title_asks_which_and_waits(user_client, db):
    c, _ = user_client
    for sid, author in (("twin-a", "Alice Writer"), ("twin-b", "Bob Author")):
        upsert_book(db, BookMetadata(title="Quiet Harbour Lights", source="google_books", source_id=sid, authors=[author]))
    db.commit()
    asked = say(c, "Add Quiet Harbour Lights to my bookshelf")
    assert "more than one book" in asked["reply"]["text"] and len(card_titles(asked["reply"])) == 2
    assert shelf_of(c) == {}, "nothing changes until the reader chooses"
    chosen = say(c, "the one by Bob Author", asked["conversation_id"])
    assert chosen["reply"]["tool"] == "shelf_choice" and "saved" in chosen["reply"]["text"]
    entry = c.get("/api/bookshelf").json()["items"]
    assert len(entry) == 1 and entry[0]["book"]["authors"] == ["Bob Author"]


def test_ambiguity_can_be_cancelled(user_client, db):
    c, _ = user_client
    for sid, author in (("twin-c", "Carol Pen"), ("twin-d", "Dan Ink")):
        upsert_book(db, BookMetadata(title="Paper Moons Rising", source="google_books", source_id=sid, authors=[author]))
    db.commit()
    asked = say(c, "Add Paper Moons Rising to my bookshelf")
    assert "cancel" not in shelf_of(c)
    reply = say(c, "never mind", asked["conversation_id"])["reply"]
    assert "left your bookshelf as it is" in reply["text"] and shelf_of(c) == {}


def test_remove_by_name_and_by_reference(user_client, db):
    c, _ = user_client
    put(c, db, "Dune")
    put(c, db, "The Alchemist")
    r = say(c, "Remove Dune from my shelf")
    assert "removed “Dune”" in r["reply"]["text"] and "Dune" not in shelf_of(c)
    nothing = say(c, "Remove Dune from my shelf", r["conversation_id"])["reply"]
    assert "isn't on your bookshelf" in nothing["text"]
    check = say(c, "Is The Alchemist on my shelf?", r["conversation_id"])
    gone = say(c, "remove that book", check["conversation_id"])["reply"]
    assert "removed “The Alchemist”" in gone["text"] and shelf_of(c) == {}


def test_ordinal_reference_after_listing(user_client, db):
    c, _ = user_client
    put(c, db, "Dune", "reading")
    put(c, db, "The Alchemist")
    listed = say(c, "show my bookshelf")
    order = card_titles(listed["reply"])
    reply = say(c, "remove the second one", listed["conversation_id"])["reply"]
    assert f"removed “{order[1]}”" in reply["text"] and list(shelf_of(c)) == [order[0]]


def test_mark_as_read_and_move(user_client, db):
    c, _ = user_client
    put(c, db, "Dune")
    assert "to Read" in say(c, "Mark Dune as read")["reply"]["text"]
    item = c.get("/api/bookshelf").json()["items"][0]
    assert item["status"] == "read" and item["finished_on"]
    reply = say(c, "I finished The Alchemist, mark it as read")["reply"]
    assert "The Alchemist" in reply["text"] and shelf_of(c)["The Alchemist"] == "read"


def test_similar_to_my_shelf_excludes_owned_books(user_client, db):
    c, _ = user_client
    put(c, db, "Dune", "read")
    put(c, db, "The Hobbit", "read")
    reply = say(c, "Find books similar to my shelf")["reply"]
    titles = card_titles(reply)
    assert reply["tool"] == "shelf_similar" and titles
    assert not {"Dune", "The Hobbit"} & set(titles)


def test_logged_out_readers_are_asked_to_log_in(client):
    for message in ("What books are currently in my bookshelf?", "Add Atomic Habits to my bookshelf", "Remove Dune from my shelf"):
        assert say(client, message)["reply"]["text"].startswith("Please log in")


def test_one_reader_can_never_touch_another_readers_shelf(user_client, other_client, db):
    a, _ = user_client
    b, b_user = other_client
    put(b, db, "Dune")
    # Context and body fields are untrusted: an injected user id or pending choice is ignored.
    r = a.post("/api/assistant/chat", json={"message": "remove Dune from my shelf", "user_id": b_user["id"],
                                             "context": {"user_id": b_user["id"]}}).json()
    assert "isn't on your bookshelf" in r["reply"]["text"]
    assert shelf_of(b) == {"Dune": "want_to_read"}
    assert "empty" in say(a, "show my bookshelf")["reply"]["text"]


def test_a_failed_write_is_never_reported_as_done(user_client, monkeypatch):
    c, _ = user_client

    def broken(*a, **k):
        raise RuntimeError("database is down")

    monkeypatch.setattr(shelf.shelf, "shelve", broken)
    reply = say(c, "Add Atomic Habits to my bookshelf")["reply"]
    assert reply["text"] == shelf.WRITE_FAILED
    assert "saved" not in reply["text"] and "Done" not in reply["text"]
    assert not [p for p in reply["payloads"] if p["type"] == "action"]
    assert shelf_of(c) == {}


def test_the_model_can_add_only_when_the_reader_asked_for_it(user_client, db, monkeypatch):
    from tests.test_assistant_llm import FakeGroq

    c, _ = user_client
    FakeGroq(monkeypatch, json.dumps({"action": "tool", "tool": "add_to_shelf", "query": "Dune by Frank Herbert"}))
    reply = say(c, "tell me about Dune, it sounds great")["reply"]
    assert shelf_of(c) == {} and "Just ask" in reply["text"]
    reply = say(c, "could you pop Dune onto my shelf for later, thanks")["reply"]
    assert shelf_of(c) == {"Dune": "want_to_read"} and "saved" in reply["text"]


def test_model_sees_the_shelf_when_the_question_is_about_it(user_client, db, monkeypatch):
    from tests.test_assistant_llm import FakeGroq, answer

    c, _ = user_client
    put(c, db, "Dune", "reading")
    groq = FakeGroq(monkeypatch, answer("Finish Dune first."))
    say(c, "My shelf is full of thrillers, what should I read next?")
    prompt = groq.calls[0]["messages"][-1]["content"]
    assert "MY_SHELF" in prompt and "Dune" in prompt
    groq.calls.clear()
    say(c, "What makes a mystery satisfying?")
    assert "MY_SHELF" not in groq.calls[0]["messages"][-1]["content"], "the shelf is only shared when relevant"


def test_classifier_keeps_general_chat_away_from_the_shelf():
    for message in ("Do I have time to read War and Peace?", "delete this conversation", "take a look at my shelf",
                    "What should I read next?", "How many pages is Dune?"):
        call = assistant.classify(message)
        assert call is None or call.tool not in assistant.SHELF_TOOLS.values(), message


def test_shelf_context_is_cleaned(user_client, db):
    from app.api.assistant import _clean_context

    cleaned = _clean_context({"pending": {"action": "drop_tables", "book_ids": [1]}, "user_id": 5})
    assert cleaned == {}
    ok = _clean_context({"pending": {"action": "add", "status": "evil", "book_ids": [1, "x", 2, 3, 4, 5]}})
    assert ok["pending"] == {"action": "add", "status": None, "book_ids": [1, 2, 3, 4]}


@pytest.fixture(autouse=True)
def _clean_shelves(db):
    yield
    db.execute(delete(BookshelfEntry))
    db.commit()
    assert db.scalar(select(BookshelfEntry.id)) is None
