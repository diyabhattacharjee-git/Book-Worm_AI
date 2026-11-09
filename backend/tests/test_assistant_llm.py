"""The assistant's model handling, with the provider replaced so no network is used."""

import json

import httpx
import pytest

from app.agents import assistant, llm
from app.core.config import get_settings
from tests.conftest import book_id_by_title


class FakeGroq:
    def __init__(self, monkeypatch, *replies):
        self.calls = []
        self.replies = list(replies)
        s = get_settings()
        monkeypatch.setattr(s, "groq_api_key", "test-key")
        monkeypatch.setattr(s, "llm_provider_order", "groq")
        monkeypatch.setattr(llm.time, "sleep", lambda _: None)

        def call(messages, json_mode, max_tokens, temperature):
            self.calls.append({"messages": messages, "json_mode": json_mode, "max_tokens": max_tokens})
            reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
            if isinstance(reply, Exception):
                raise reply
            return llm.LLMResult(reply, "groq", get_settings().groq_model)

        monkeypatch.setitem(llm._CALLERS, "groq", call)


@pytest.fixture(autouse=True)
def _reset(db):
    from sqlalchemy import delete

    from app.models.book import ExternalCache

    db.execute(delete(ExternalCache))
    db.commit()
    llm.reset_state()
    yield
    llm.reset_state()


def answer(text, book_ids=()):
    return json.dumps({"action": "answer", "reply": text, "book_ids": list(book_ids)})


def status_error(code, retry_after=None):
    headers = {"retry-after": str(retry_after)} if retry_after else {}
    response = httpx.Response(code, headers=headers, request=httpx.Request("POST", "https://groq.test"))
    return httpx.HTTPStatusError(f"HTTP {code}", request=response.request, response=response)


def test_default_model_is_the_requested_one():
    from app.core.config import Settings

    assert Settings.model_fields["groq_model"].default == "openai/gpt-oss-120b"


def test_general_question_uses_one_model_call_and_real_book_cards(client, db, monkeypatch):
    bid = book_id_by_title(db, "The Alchemist")
    groq = FakeGroq(monkeypatch, answer("A shepherd follows a dream.", [bid, 999999]))
    r = client.post("/api/assistant/chat", json={"message": "What is The Alchemist about?"}).json()
    assert len(groq.calls) == 1 and groq.calls[0]["json_mode"]
    assert r["reply"]["text"] == "A shepherd follows a dream." and r["reply"]["source"] == "llm"
    shown = [i["book"]["id"] for i in r["reply"]["payloads"][0]["items"]]
    assert shown == [bid], "an id the model invented is dropped"


def test_follow_up_receives_the_earlier_conversation(client, db, monkeypatch):
    bid = book_id_by_title(db, "The Alchemist")
    groq = FakeGroq(monkeypatch, answer("A shepherd follows a dream.", [bid]), answer("Yes, it's an easy read."))
    first = client.post("/api/assistant/chat", json={"message": "What is The Alchemist about?"}).json()
    client.post("/api/assistant/chat", json={"message": "Is it hard for a teenager?", "context": first["context"]})
    second = groq.calls[1]["messages"]
    assert [m["role"] for m in second] == ["system", "user", "assistant", "user"]
    assert "shepherd" in second[2]["content"] and "Is it hard for a teenager?" in second[3]["content"]
    assert "The Alchemist" in second[3]["content"], "the book under discussion stays in the catalogue context"


def test_logged_in_history_comes_from_the_saved_conversation(user_client, monkeypatch):
    c, _ = user_client
    groq = FakeGroq(monkeypatch, answer("First answer."), answer("Second answer."))
    cid = c.post("/api/assistant/chat", json={"message": "Tell me about reading habits"}).json()["conversation_id"]
    c.post("/api/assistant/chat", json={"message": "and then?", "conversation_id": cid})
    assert "First answer." in groq.calls[1]["messages"][2]["content"]
    assert len(c.get(f"/api/assistant/conversations/{cid}").json()["messages"]) == 4


def test_rules_handle_clear_requests_without_the_model(client, monkeypatch):
    groq = FakeGroq(monkeypatch, "unused")
    client.post("/api/assistant/chat", json={"message": "hello"})
    client.post("/api/assistant/chat", json={"message": "Compare Deep Work and Atomic Habits"})
    assert groq.calls == []


def test_identical_first_question_comes_from_the_cache(client, monkeypatch):
    groq = FakeGroq(monkeypatch, answer("Cached answer."))
    for _ in range(2):
        r = client.post("/api/assistant/chat", json={"message": "Who wrote the Odyssey and why does it matter?"}).json()
        assert r["reply"]["text"] == "Cached answer."
    assert len(groq.calls) == 1


def test_model_can_only_choose_read_only_tools(client, monkeypatch):
    groq = FakeGroq(monkeypatch, json.dumps({"action": "tool", "tool": "create_reading_plan", "query": "plan"}))
    r = client.post("/api/assistant/chat", json={"message": "books about ancient history please"}).json()
    assert len(groq.calls) == 1
    assert r["reply"]["tool"] == "search_books" and r["reply"]["degraded"] is True, "invalid tool falls back, labelled"


def test_rate_limit_is_respected_and_reported_honestly(client, monkeypatch):
    groq = FakeGroq(monkeypatch, status_error(429, retry_after=42))
    r = client.post("/api/assistant/chat", json={"message": "books about machine learning for beginners"})
    assert r.status_code == 200
    reply = r.json()["reply"]
    assert reply["degraded"] is True and "unavailable" in reply["text"], "real matches, clearly labelled as a fallback"
    assert reply["payloads"], "the books are real catalogue records"
    assert llm.retry_after_seconds() >= 30
    client.post("/api/assistant/chat", json={"message": "books about machine learning for experts"})
    assert len(groq.calls) == 1, "no second call while the provider is cooling down"


def test_outage_with_nothing_to_show_is_an_error_and_saves_nothing(user_client, monkeypatch):
    c, _ = user_client
    FakeGroq(monkeypatch, status_error(429, retry_after=30))
    r = c.post("/api/assistant/chat", json={"message": "qwertyzzz plugh xyzzy"})
    assert r.status_code == 503 and int(r.headers["retry-after"]) > 0
    assert c.get("/api/assistant/conversations").json() == [], "a failed turn leaves no half-saved chat"


def test_bad_request_does_not_pause_the_provider(monkeypatch):
    FakeGroq(monkeypatch, status_error(400))
    with pytest.raises(llm.LLMUnavailable):
        llm.complete("s", "u")
    assert llm.is_available(), "one rejected request says nothing about the provider"


def test_bad_key_pauses_for_a_long_time(monkeypatch):
    FakeGroq(monkeypatch, status_error(401))
    with pytest.raises(llm.LLMUnavailable):
        llm.complete("s", "u")
    assert llm.retry_after_seconds() > 1800


def test_transient_failure_is_retried_once(monkeypatch):
    groq = FakeGroq(monkeypatch, status_error(503), "ok")
    assert llm.complete("s", "u").text == "ok"
    assert len(groq.calls) == 2


def test_empty_reply_does_not_pause_the_provider(monkeypatch):
    FakeGroq(monkeypatch, "   ")
    with pytest.raises(llm.LLMUnavailable):
        llm.complete("s", "u")
    assert llm.is_available()


def test_blank_message_is_rejected(client):
    assert client.post("/api/assistant/chat", json={"message": "   "}).status_code == 422


def test_ordinal_references_pick_the_right_book(db):
    ids = [book_id_by_title(db, t) for t in ("Dune", "The Alchemist", "Deep Work")]
    picked = assistant._resolve_books(db, "books like the second one", {"last_book_ids": ids})
    assert [b.id for b in picked] == [ids[1]]


def test_everyday_uses_of_price_words_are_not_marketplace_searches():
    assert assistant.classify("What's the deal with the ending of Dune?") is None
    assert assistant.classify("Show me my wishlist").tool == "show_shelf"
    assert assistant.classify("Is ₹300 a fair price for The Alchemist?").tool == "find_used_copy"
