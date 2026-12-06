from __future__ import annotations

import json
import logging
import threading
from collections.abc import AsyncIterator, Iterator
from datetime import datetime, timezone
from typing import get_args

from fastapi import APIRouter, Depends, HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.concurrency import iterate_in_threadpool
from starlette.requests import ClientDisconnect

from app.agents import assistant, llm
from app.core.errors import not_found
from app.core.ratelimit import rate_limit
from app.db.session import SessionLocal, get_db
from app.models.reading import Conversation, ConversationMessage
from app.models.user import User
from app.security.deps import get_current_user, get_current_user_optional
from app.services.bookshelf import STATUSES

logger = logging.getLogger("bookworm.assistant.api")

router = APIRouter(prefix="/assistant", tags=["assistant"])

PERSISTENCE_NOTE = ("When you're logged in, conversations are saved to your account so you can continue them; you "
                    "can delete one or all at any time. When logged out, nothing is stored on the server.")
MAX_CONTEXT_IDS = 10
DEFAULT_RETRY_SECONDS = 30
UNAVAILABLE = "I'm sorry, I can't answer just now. Please try again in a moment."
STREAM_FAILED = "I'm sorry, something went wrong while I was answering. Please try again."
PENDING_ACTIONS = {"add", "remove", "status", "check"}
TOOL_NAMES = {*get_args(assistant.ToolName), "chat"}
CHAT_LIMITS = [Depends(rate_limit("assistant", 20, 60)), Depends(rate_limit("assistant_day", 300, 86400))]


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=1000)
    conversation_id: int | None = None
    # Only for logged-out users: the context returned by the previous reply.
    context: dict | None = None

    @field_validator("message")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("Type a message first")
        return v


def _clean_history(raw: object) -> list[dict]:
    if not isinstance(raw, list):
        return []
    out = []
    for m in raw[-assistant.HISTORY_MESSAGES:]:
        if isinstance(m, dict) and m.get("role") in ("user", "assistant") and isinstance(m.get("content"), str):
            out.append({"role": m["role"], "content": m["content"][:assistant.HISTORY_CHARS]})
    return out


def _clean_context(ctx: dict | None) -> dict:
    """Context from the client is untrusted: keep only known keys with safe types."""
    ctx = ctx or {}
    out: dict = {}
    ids = ctx.get("last_book_ids")
    if isinstance(ids, list):
        out["last_book_ids"] = [i for i in ids if isinstance(i, int)][:MAX_CONTEXT_IDS]
    ls = ctx.get("last_search")
    if isinstance(ls, dict) and isinstance(ls.get("text"), str) and isinstance(ls.get("semantic_text"), str):
        allowed = {"text", "semantic_text", "pages_max", "pages_min", "language", "level", "similar_to_book_id",
                   "similar_to_title", "used_only", "sort_by_price", "notes"}
        out["last_search"] = {k: v for k, v in ls.items() if k in allowed}
    if ctx.get("last_tool") in TOOL_NAMES:
        out["last_tool"] = ctx["last_tool"]
    pending = ctx.get("pending")
    if isinstance(pending, dict) and pending.get("action") in PENDING_ACTIONS and isinstance(pending.get("book_ids"), list):
        status = pending.get("status")
        out["pending"] = {"action": pending["action"], "status": status if status in STATUSES else None,
                          "book_ids": [i for i in pending["book_ids"] if isinstance(i, int)][:4]}
    return out


def _saved_history(db: Session, conversation_id: int) -> list[dict]:
    rows = list(db.scalars(select(ConversationMessage).where(ConversationMessage.conversation_id == conversation_id)
                           .order_by(ConversationMessage.id.desc()).limit(assistant.HISTORY_MESSAGES)))
    return [assistant.history_entry(m.role, m.content, m.payload) for m in reversed(rows)]


def _load_turn(db: Session, user: User | None, conversation_id: int | None, client_context: dict | None
               ) -> tuple[Conversation | None, dict, list[dict]]:
    """The conversation (owned by `user`), its context and recent history. Logged-out readers send their own."""
    conv = None
    if user:
        if conversation_id:
            conv = db.get(Conversation, conversation_id)
            if not conv or conv.user_id != user.id:
                raise not_found("Conversation")
        ctx = _clean_context(dict(conv.context or {})) if conv else {}
        history = _saved_history(db, conv.id) if conv else []
    else:
        ctx = _clean_context(client_context)
        history = _clean_history((client_context or {}).get("history"))
    return conv, ctx, history


def _save_turn(db: Session, user: User | None, conv: Conversation | None, message: str, reply: dict, ctx: dict,
               history: list[dict]) -> dict:
    """Store a finished turn (logged in) or hand the context back to the client (logged out)."""
    ctx = _clean_context(ctx)
    text = message.strip()
    if user and conv is None:
        conv = Conversation(user_id=user.id, title=text[:80], context={})
        db.add(conv)
        db.flush()
    if conv:
        payload = {k: reply[k] for k in ("tool", "routed_by", "source", "payloads", "suggestions", "degraded")}
        db.add(ConversationMessage(conversation_id=conv.id, role="user", content=text))
        db.add(ConversationMessage(conversation_id=conv.id, role="assistant", content=reply["text"], payload=payload))
        conv.context = ctx
        conv.updated_at = datetime.now(timezone.utc)
        db.commit()
    else:
        ctx["history"] = [*history, assistant.history_entry("user", text),
                          assistant.history_entry("assistant", reply["text"], reply)][-assistant.HISTORY_MESSAGES:]
    return {"conversation_id": conv.id if conv else None, "reply": reply, "context": None if conv else ctx,
            "persisted": conv is not None}


@router.post("/chat", dependencies=CHAT_LIMITS)
def chat(body: ChatIn, user: User | None = Depends(get_current_user_optional), db: Session = Depends(get_db)):
    conv, ctx, history = _load_turn(db, user, body.conversation_id, body.context)
    try:
        reply = assistant.respond(db, user, body.message, ctx, history)
    except assistant.AssistantUnavailable as exc:
        # Nothing is saved, so the reader can retry the same message without duplicating it.
        retry = exc.retry_after or DEFAULT_RETRY_SECONDS
        raise HTTPException(status_code=503, detail=UNAVAILABLE, headers={"Retry-After": str(retry)})
    return _save_turn(db, user, conv, body.message, reply, ctx, history)


class EventStream(StreamingResponse):
    """Server-Sent Events that end quietly when the reader goes away, and always stop the work behind them.

    Servers report a disconnect either as an `http.disconnect` message (ASGI < 2.4, handled by Starlette)
    or by failing the next send (ASGI 2.4, surfacing as ClientDisconnect); both close the event generator."""

    async def __call__(self, scope, receive, send) -> None:
        try:
            await super().__call__(scope, receive, send)
        except ClientDisconnect:
            pass
        finally:
            aclose = getattr(self.body_iterator, "aclose", None)
            if aclose is not None:
                await aclose()


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(jsonable_encoder(data), ensure_ascii=False)}\n\n"


def _stream_turn(user_id: int | None, conversation_id: int | None, message: str, client_context: dict | None,
                 cancel: threading.Event) -> Iterator[str]:
    """The streamed turn, run in a worker thread with its own database session.

    Who the reader is was settled from the session cookie before streaming began (`user_id`); it is never
    taken from the message, the model or the client context. The turn is saved only once it is complete,
    so a cancelled or failed stream leaves nothing half-written."""
    yield ": stream open\n\n"
    db = SessionLocal()
    try:
        user = db.get(User, user_id) if user_id else None
        conv, ctx, history = _load_turn(db, user, conversation_id, client_context)
        yield _sse("start", {"persisted": user is not None})
        final = None
        try:
            for kind, data in assistant.stream_respond(db, user, message, ctx, history, cancelled=cancel.is_set):
                if cancel.is_set():
                    return
                if kind == "final":
                    final = data
                    break
                yield _sse(kind, data)
        except assistant.AssistantUnavailable as exc:
            db.rollback()
            yield _sse("error", {"message": UNAVAILABLE, "retry_after": exc.retry_after or DEFAULT_RETRY_SECONDS})
            return
        if final is None or cancel.is_set():
            db.rollback()
            return
        yield _sse("done", _save_turn(db, user, conv, message, final, ctx, history))
    except Exception:
        logger.exception("assistant stream failed")
        db.rollback()
        yield _sse("error", {"message": STREAM_FAILED, "retry_after": None})
    finally:
        db.close()


@router.post("/chat/stream", dependencies=CHAT_LIMITS)
def chat_stream(body: ChatIn, user: User | None = Depends(get_current_user_optional), db: Session = Depends(get_db)):
    """The chat reply as Server-Sent Events: start, status*, delta*, then done (or error).

    `delta` events carry the model's text as it is generated; `done` carries the complete reply in the same
    shape as POST /chat, whose text is authoritative."""
    if user and body.conversation_id:  # ownership errors are ordinary HTTP errors, before any streaming
        conv = db.get(Conversation, body.conversation_id)
        if not conv or conv.user_id != user.id:
            raise not_found("Conversation")
    user_id = user.id if user else None
    cancel = threading.Event()
    turn = _stream_turn(user_id, body.conversation_id if user else None, body.message, None if user else body.context, cancel)

    async def events() -> AsyncIterator[str]:
        try:
            async for chunk in iterate_in_threadpool(turn):
                yield chunk
        finally:
            cancel.set()  # the reader left or the stream ended: stop work at the next step
            try:
                # Not running at this point (a cancelled thread step is waited for), so closing it releases
                # its database session and the model's HTTP stream now rather than at garbage collection.
                turn.close()
            except ValueError:
                pass

    return EventStream(events(), media_type="text/event-stream",
                       headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"})


@router.get("/status")
def status():
    return {"llm": llm.status(), "persistence": PERSISTENCE_NOTE,
            "fallback": "Without an LLM, requests are routed by rules and answered from catalogue, recommendation "
                        "and marketplace services directly."}


@router.get("/conversations")
def list_conversations(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.execute(
        select(Conversation.id, Conversation.title, Conversation.updated_at, func.count(ConversationMessage.id))
        .outerjoin(ConversationMessage, ConversationMessage.conversation_id == Conversation.id)
        .where(Conversation.user_id == user.id).group_by(Conversation.id).order_by(Conversation.updated_at.desc())
    ).all()
    return [{"id": i, "title": t, "updated_at": u, "messages": n} for i, t, u, n in rows]


@router.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    conv = db.get(Conversation, conversation_id)
    if not conv or conv.user_id != user.id:
        raise not_found("Conversation")
    return {"id": conv.id, "title": conv.title, "messages": [
        {"id": m.id, "role": m.role, "content": m.content, "payload": m.payload, "created_at": m.created_at}
        for m in conv.messages]}


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    conv = db.get(Conversation, conversation_id)
    if not conv or conv.user_id != user.id:
        raise not_found("Conversation")
    db.delete(conv)
    db.commit()


@router.delete("/conversations", status_code=204)
def clear_conversations(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    for conv in db.scalars(select(Conversation).where(Conversation.user_id == user.id)):
        db.delete(conv)
    db.commit()
