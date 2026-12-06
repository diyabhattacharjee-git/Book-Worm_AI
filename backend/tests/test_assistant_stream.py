"""The assistant's Server-Sent Events stream: real incremental model output, honest failures, nothing half-saved."""

import json
import threading

import anyio
import pytest
from sqlalchemy import delete, func, select

from app.agents import assistant, llm
from app.agents.assistant import BOOKS_MARK, TOOL_MARK, StreamParser
from app.core.config import get_settings
from app.main import app
from app.models.book import ExternalCache
from app.models.reading import Conversation, ConversationMessage
from tests.conftest import book_id_by_title
from tests.test_assistant_llm import status_error

URL = "/api/assistant/chat/stream"


class FakeStream:
    """Stands in for Groq's streaming API: each call yields the next script's pieces one at a time.

    A piece that is an Exception is raised at that point, as a dropped connection would be."""

    def __init__(self, monkeypatch, *scripts, provider="groq", second_key=""):
        self.scripts = [list(s) for s in scripts]
        self.calls: list[dict] = []
        self.closed = threading.Event()
        self.produced: list[str] = []
        s = get_settings()
        monkeypatch.setattr(s, "groq_api_key", "test-key")
        monkeypatch.setattr(s, "groq_api_key_2", second_key)
        monkeypatch.setattr(s, "llm_provider_order", provider)
        monkeypatch.setattr(llm.time, "sleep", lambda _: None)
        monkeypatch.setitem(llm._STREAMERS, provider, self)

    def __call__(self, messages, max_tokens, temperature, api_key=None):
        self.calls.append({"messages": messages, "max_tokens": max_tokens, "key": api_key})
        script = self.scripts.pop(0) if len(self.scripts) > 1 else self.scripts[0]
        return self._run(script)

    def _run(self, script):
        try:
            for piece in script:
                if callable(piece) and not isinstance(piece, Exception):
                    piece = piece()
                if isinstance(piece, Exception):
                    raise piece
                self.produced.append(piece)
                yield piece
        finally:
            self.closed.set()


@pytest.fixture(autouse=True)
def _reset(db):
    db.execute(delete(ExternalCache))
    db.execute(delete(ConversationMessage))
    db.execute(delete(Conversation))
    db.commit()
    llm.reset_state()
    yield
    llm.reset_state()


def read_events(response) -> list[tuple[str, dict]]:
    assert response.status_code == 200, response.read()
    assert response.headers["content-type"].startswith("text/event-stream")
    assert "no-cache" in response.headers["cache-control"]
    events, event = [], None
    for line in response.iter_lines():
        if line.startswith("event: "):
            event = line[7:]
        elif line.startswith("data: "):
            events.append((event, json.loads(line[6:])))
    return events


def stream(c, message, **body):
    with c.stream("POST", URL, json={"message": message, **body}) as r:
        return read_events(r)


def deltas(events) -> str:
    return "".join(d["text"] for e, d in events if e == "delta")


def final(events) -> dict:
    kinds = [e for e, _ in events]
    assert kinds[0] == "start" and kinds[-1] in ("done", "error") and kinds.count("done") + kinds.count("error") == 1
    return events[-1][1]


# ---------------------------------------------------------------- the parser


@pytest.mark.parametrize("split", [1, 2, 3, 5, 7, 13])
def test_parser_never_leaks_a_marker_however_the_text_is_split(split):
    reply = f"Here are two cosy picks for you.\n\n{BOOKS_MARK}\n" + json.dumps(
        [{"title": "Dune", "author": "Frank Herbert", "why": "Epic", "id": None}])
    p = StreamParser()
    shown = "".join(p.feed(reply[i:i + split]) for i in range(0, len(reply), split)) + p.finish()
    assert shown == "Here are two cosy picks for you.\n\n"
    assert "<" not in shown
    turn = p.turn()
    assert turn.action == "answer" and turn.suggest[0]["title"] == "Dune" and turn.reply == "Here are two cosy picks for you."


def test_parser_holds_back_only_a_possible_marker_start():
    p = StreamParser()
    assert p.feed("Read it slowly <") == "Read it slowly "
    assert p.feed("3 times.") == "<3 times."
    assert p.finish() == ""


def test_parser_tool_and_legacy_json_replies_show_nothing():
    tool = StreamParser()
    assert tool.feed(TOOL_MARK[:4]) == "" and tool.feed(TOOL_MARK[4:] + '{"tool":"find_used_copy","query":"used Dune"}') == ""
    assert tool.finish() == "" and tool.turn().tool == "find_used_copy"
    legacy = StreamParser()
    assert legacy.feed('{"action":"answer","reply":"Hi there!","book_ids":[]}') == ""
    assert legacy.turn().reply == "Hi there!"


def test_parser_bad_trailer_keeps_the_text():
    p = StreamParser()
    p.feed(f"Try these.\n{BOOKS_MARK}\n[not json")
    turn = p.turn()
    assert turn.reply == "Try these." and turn.suggest == [] and turn.book_ids == []


# ---------------------------------------------------------------- the endpoint


def test_text_arrives_as_several_deltas_and_done_has_the_whole_reply(client, monkeypatch):
    fake = FakeStream(monkeypatch, ["A good **mystery** ", "plays fair ", "with the reader."])
    events = stream(client, "What makes a mystery satisfying?")
    assert [d["text"] for e, d in events if e == "delta"] == ["A good **mystery** ", "plays fair ", "with the reader."]
    done = final(events)
    assert done["reply"]["text"] == "A good **mystery** plays fair with the reader."
    assert done["reply"]["routed_by"] == "llm" and not done["reply"]["degraded"]
    assert done["persisted"] is False and done["context"]["history"][-1]["role"] == "assistant"
    assert fake.calls[0]["messages"][0]["content"] == assistant.STREAM_SYSTEM


def test_books_after_the_marker_become_real_cards_and_never_show_as_text(client, db, monkeypatch):
    dune = book_id_by_title(db, "Dune")
    trailer = json.dumps([{"title": "Dune", "author": "Frank Herbert", "why": "Vast and political", "id": dune}])
    FakeStream(monkeypatch, ["Here's a classic you'll ", "love.\n<<<BO", "OKS>>>\n", trailer[:20], trailer[20:]])
    events = stream(client, "Recommend me some epic science fiction")
    assert deltas(events) == "Here's a classic you'll love.\n"
    reply = final(events)["reply"]
    cards = [i for p in reply["payloads"] if p["type"] == "books" for i in p["items"]]
    assert [c["book"]["id"] for c in cards] == [dune] and cards[0]["why"] == "Vast and political"
    assert BOOKS_MARK not in reply["text"]


def test_a_tool_request_streams_status_then_the_tool_answer(client, monkeypatch):
    FakeStream(monkeypatch, [TOOL_MARK, '{"tool":"find_used_copy",', '"query":"used copy of Dune"}'])
    events = stream(client, "I'd like a cheaper secondhand Dune")
    assert ("status", {"text": "Looking that up for you…"}) in events
    reply = final(events)["reply"]
    assert reply["tool"] == "find_used_copy" and deltas(events) == reply["text"]
    assert TOOL_MARK not in deltas(events)


def test_shelf_requests_are_answered_by_tools_not_the_model(user_client, db, monkeypatch):
    c, _ = user_client
    fake = FakeStream(monkeypatch, ["should not be used"])
    assert c.post("/api/bookshelf", json={"book_id": book_id_by_title(db, "Dune"), "status": "reading"}).status_code == 201
    events = stream(c, "What books are currently in my bookshelf?")
    assert ("status", {"text": "Checking your bookshelf…"}) in events
    done = final(events)
    assert done["reply"]["tool"] == "show_shelf" and "Dune" in json.dumps(done["reply"]["payloads"])
    assert fake.calls == []


def test_failover_happens_before_any_text_is_shown(client, monkeypatch):
    s = get_settings()
    FakeStream(monkeypatch, [ConnectionError("groq down")])
    monkeypatch.setattr(s, "hf_token", "hf-test")
    monkeypatch.setattr(s, "hf_model", "test/model")
    monkeypatch.setattr(s, "llm_provider_order", "groq,huggingface")
    monkeypatch.setitem(llm._STREAMERS, "huggingface", lambda m, t, temp: iter(["Backup ", "answer."]))
    events = stream(client, "What makes a mystery satisfying?")
    assert deltas(events) == "Backup answer." and final(events)["reply"]["text"] == "Backup answer."


def test_a_reply_cut_off_midway_is_kept_and_marked(user_client, monkeypatch):
    c, _ = user_client
    FakeStream(monkeypatch, ["Mysteries work when ", "clues are fair", ConnectionError("reset")])
    events = stream(c, "What makes a mystery satisfying?")
    done = final(events)
    assert done["reply"]["degraded"] is True
    assert done["reply"]["text"].startswith("Mysteries work when clues are fair")
    assert done["reply"]["text"].endswith(assistant.CUT_OFF_NOTE)
    assert "cut off" in deltas(events) or "cut off" in done["reply"]["text"]


def test_no_model_at_all_gives_an_honest_error_event_and_saves_nothing(user_client, db, monkeypatch):
    c, _ = user_client
    FakeStream(monkeypatch, [ConnectionError("down")])
    events = stream(c, "What makes a mystery satisfying?")
    kind, data = events[-1]
    from app.api.assistant import UNAVAILABLE

    assert kind == "error" and data["retry_after"] and data["message"] == UNAVAILABLE
    assert deltas(events) == ""
    assert db.scalar(select(func.count(Conversation.id))) == 0


def test_logged_in_turns_are_saved_once_complete(user_client, monkeypatch):
    c, _ = user_client
    FakeStream(monkeypatch, ["Short answer: ", "clues."], ["Then pick ", "a cosy one."])
    done = final(stream(c, "What makes a mystery satisfying?"))
    assert done["persisted"] is True and done["context"] is None
    cid = done["conversation_id"]
    second = final(stream(c, "And for a beginner?", conversation_id=cid))
    assert second["conversation_id"] == cid
    messages = c.get(f"/api/assistant/conversations/{cid}").json()["messages"]
    assert [(m["role"], m["content"]) for m in messages] == [
        ("user", "What makes a mystery satisfying?"), ("assistant", "Short answer: clues."),
        ("user", "And for a beginner?"), ("assistant", "Then pick a cosy one.")]


def test_someone_elses_conversation_is_refused_before_streaming(user_client, other_client, monkeypatch):
    a, _ = user_client
    b, _ = other_client
    FakeStream(monkeypatch, ["Hello."])
    cid = final(stream(a, "What makes a mystery satisfying?"))["conversation_id"]
    r = b.post(URL, json={"message": "hi", "conversation_id": cid})
    assert r.status_code == 404 and not r.headers["content-type"].startswith("text/event-stream")


def test_stream_needs_the_csrf_header_and_a_valid_body(client):
    from fastapi.testclient import TestClient

    bare = TestClient(app)
    assert bare.post(URL, json={"message": "hi"}).status_code == 403
    assert client.post(URL, json={"message": ""}).status_code == 422


# ---------------------------------------------------------------- real streaming over ASGI


def _scope(cookie: str | None = None, spec_version: str = "2.4") -> dict:
    headers = [(b"host", b"testserver"), (b"content-type", b"application/json"), (b"x-requested-with", b"XMLHttpRequest")]
    if cookie:
        headers.append((b"cookie", cookie.encode()))
    return {"type": "http", "asgi": {"version": "3.0", "spec_version": spec_version}, "http_version": "1.1", "method": "POST",
            "scheme": "http", "path": URL, "raw_path": URL.encode(), "query_string": b"", "root_path": "",
            "headers": headers, "client": ("127.0.0.1", 50000), "server": ("testserver", 80)}


def test_text_reaches_the_reader_while_the_model_is_still_writing(client, monkeypatch):
    """The model's second piece is only produced after the first one has been sent to the reader.
    A buffered (fake) stream would deadlock here and the reply would be cut off."""
    first_sent = threading.Event()

    def second_piece():
        assert first_sent.wait(5), "the first delta was not sent before the model finished"
        return "and the second."

    FakeStream(monkeypatch, ["The first part, ", second_piece])
    chunks: list[bytes] = []
    body = json.dumps({"message": "What makes a mystery satisfying?"}).encode()

    async def run():
        sent = False

        async def receive():
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": body, "more_body": False}
            await anyio.sleep_forever()

        async def send(message):
            if message["type"] == "http.response.body" and message.get("body"):
                chunks.append(message["body"])
                if b"event: delta" in message["body"]:
                    first_sent.set()

        await app(_scope(), receive, send)

    anyio.run(run)
    text = b"".join(chunks).decode()
    assert text.startswith(": stream open")
    assert "event: done" in text and "and the second." in text and "cut off" not in text
    first_delta = next(i for i, c in enumerate(chunks) if b"event: delta" in c)
    assert first_delta < len(chunks) - 1


@pytest.mark.parametrize("spec_version", ["2.3", "2.4"])
def test_reader_leaving_stops_the_model_and_saves_nothing(user_client, db, monkeypatch, spec_version):
    """ASGI 2.3 servers announce a disconnect with http.disconnect; 2.4 servers fail the next send."""
    c, _ = user_client
    cookie = "; ".join(f"{k}={v}" for k, v in c.cookies.items())
    left = threading.Event()

    def after_leaving():
        assert left.wait(5)
        return "this piece is generated after the reader left. "

    fake = FakeStream(monkeypatch, ["One. ", after_leaving, *["never produced. "] * 50])
    body = json.dumps({"message": "What makes a mystery satisfying?"}).encode()

    async def run():
        state = {"sent": False}
        disconnect = anyio.Event()

        async def receive():
            if not state["sent"]:
                state["sent"] = True
                return {"type": "http.request", "body": body, "more_body": False}
            await disconnect.wait()
            return {"type": "http.disconnect"}

        async def send(message):
            if left.is_set() and spec_version == "2.4":
                raise OSError("connection closed by the reader")
            if message["type"] == "http.response.body" and b"event: delta" in message.get("body", b""):
                disconnect.set()
                left.set()

        await app(_scope(cookie, spec_version), receive, send)  # ends quietly: no error for a reader leaving

    anyio.run(run)
    assert fake.closed.wait(5), "the model's stream was not closed"
    assert "never produced. " not in fake.produced
    assert db.scalar(select(func.count(Conversation.id))) == 0, "a cancelled turn must not be saved"


def test_streaming_alternates_between_two_groq_keys(monkeypatch):
    fake = FakeStream(monkeypatch, ["Hello ", "there."], second_key="second-key")
    for _ in range(3):
        assert "".join(llm.stream("s", "u")) == "Hello there."
    assert [c["key"] for c in fake.calls] == ["test-key", "second-key", "test-key"]


def test_streaming_moves_to_the_other_key_when_one_is_rate_limited(monkeypatch):
    fake = FakeStream(monkeypatch, [status_error(429, retry_after=5)], ["From ", "key two."], second_key="second-key")
    assert "".join(llm.stream("s", "u")) == "From key two."
    assert [c["key"] for c in fake.calls] == ["test-key", "second-key"]
