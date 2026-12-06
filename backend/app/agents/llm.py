"""Optional LLM provider layer: Groq -> Hugging Face -> Ollama -> none.

* Only providers the user configured are tried; nothing paid is ever added
  automatically. Hugging Face uses Inference Providers (HF_PROVIDER, default
  "auto"), which a free account can only use within its monthly free credits.
* A rate limit pauses that provider for as long as it asks (Retry-After), transient
  errors are retried once, and requests the provider rejected don't pause it at all.
  If no provider can answer, LLMUnavailable tells the caller when to try again.
* Groq may have two API keys (GROQ_API_KEY, GROQ_API_KEY_2, from different accounts). Each key is its
  own slot with its own cooldown, and successive requests start from alternating keys, so the load is
  shared equally. When one key is rate-limited the request moves straight to the other key, and only
  then to the next provider.
* LLM output is treated as untrusted: callers validate it before use.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import timedelta

import httpx
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.integrations.http import cache_get, cache_put

logger = logging.getLogger("bookworm.llm")

COOLDOWN_SECONDS = 30
RATE_LIMIT_COOLDOWN_SECONDS = 60
# Errors that won't fix themselves quickly (bad key, no credits): skip the provider for an hour.
LONG_COOLDOWN_SECONDS = 3600
PERSISTENT_STATUSES = (401, 402, 403)
BAD_REQUEST_STATUSES = (400, 404, 413, 422)
# Reasoning models spend completion tokens thinking before they answer.
REASONING_HEADROOM = 512
TRANSIENT_RETRY_DELAY_SECONDS = 0.5
# Per-minute token limits clear within seconds, so a short wait beats failing the reader's message.
SHORT_RATE_LIMIT_WAIT_SECONDS = 8
RESPONSE_CACHE_TTL = timedelta(hours=6)


def _is_reasoning(model: str) -> bool:
    return "gpt-oss" in model.lower()


@dataclass
class LLMResult:
    text: str
    provider: str
    model: str


class LLMUnavailable(Exception):
    def __init__(self, message: str, retry_after: int | None = None):
        super().__init__(message)
        self.retry_after = retry_after


class LLMStreamInterrupted(LLMUnavailable):
    """The provider failed after part of a streamed reply had already been passed on."""


# Cooldowns and errors are kept per slot: "groq:1", "groq:2" (one per Groq key), "huggingface", "ollama".
_cooldown: dict[str, float] = {}
_last_error: dict[str, str] = {}
_lock = threading.Lock()
_groq_turn = 0  # which Groq key the next request starts with


@dataclass(frozen=True)
class _Slot:
    provider: str
    slot_id: str
    api_key: str | None = None  # only Groq slots carry their own key


def _configured() -> list[str]:
    s = get_settings()
    order = [p.strip() for p in s.llm_provider_order.split(",") if p.strip()]
    available = {
        "groq": bool(s.groq_keys and s.groq_model),
        "huggingface": bool(s.hf_token and s.hf_model),
        "ollama": bool(s.ollama_base_url and s.ollama_model),
    }
    return [p for p in order if available.get(p)]


def _groq_slot_ids() -> list[str]:
    return [f"groq:{n}" for n in range(1, len(get_settings().groq_keys) + 1)]


def _slots(*, rotate: bool = False) -> list[_Slot]:
    """Every configured provider slot in the order to try them.

    With rotate=True (one call per request), the Groq keys take turns at going first."""
    global _groq_turn
    out: list[_Slot] = []
    for provider in _configured():
        if provider != "groq":
            out.append(_Slot(provider, provider))
            continue
        keys = get_settings().groq_keys
        start = 0
        if rotate:
            with _lock:
                start = _groq_turn % len(keys)
                _groq_turn += 1
        for i in range(len(keys)):
            n = (start + i) % len(keys)
            out.append(_Slot("groq", f"groq:{n + 1}", keys[n]))
    return out


def _slot_ids_of(provider: str) -> list[str]:
    return _groq_slot_ids() if provider == "groq" else [provider]


def status() -> dict:
    s = get_settings()
    now = time.time()
    providers = {}
    for name, model, configured in (
        ("groq", s.groq_model, bool(s.groq_keys)),
        ("huggingface", s.hf_model, bool(s.hf_token and s.hf_model)),
        ("ollama", s.ollama_model, bool(s.ollama_base_url and s.ollama_model)),
    ):
        ids = _slot_ids_of(name) if configured else [name]
        ready = [i for i in ids if _cooldown.get(i, 0) <= now]
        providers[name] = {
            "configured": configured,
            "model": model if configured else None,
            "cooling_down": configured and not ready,
            "last_error": next((_last_error[i] for i in ids if i in _last_error), None),
        }
        if name == "groq" and configured:
            providers[name].update(keys=len(ids), keys_ready=len(ready))
    active = list(dict.fromkeys(sl.provider for sl in _slots() if _cooldown.get(sl.slot_id, 0) <= now))
    return {"providers": providers, "active_order": active, "mode": f"llm:{active[0]}" if active else "deterministic"}


def is_available() -> bool:
    now = time.time()
    return any(_cooldown.get(sl.slot_id, 0) <= now for sl in _slots())


def _http_details(exc: Exception) -> tuple[int | None, int | None]:
    """(status code, Retry-After seconds) from an SDK or httpx exception."""
    response = getattr(exc, "response", None)
    status = getattr(exc, "status_code", None) or getattr(response, "status_code", None)
    raw = response.headers.get("retry-after") if response is not None else None
    try:
        retry_after = max(1, int(float(raw))) if raw else None
    except ValueError:
        retry_after = None
    return status, retry_after


def _mark_failure(provider: str, exc: Exception) -> None:
    """Pause a provider slot (one Groq key, or another provider) only when calling it again soon would be wasted."""
    status, retry_after = _http_details(exc)
    message = f"{type(exc).__name__}: {exc}"
    if status in BAD_REQUEST_STATUSES:  # this request was the problem, not the provider
        wait = 0
    elif status in PERSISTENT_STATUSES or any(k in message for k in ("Invalid API Key", "no remaining credits")):
        wait = LONG_COOLDOWN_SECONDS
    elif status == 429:
        wait = min(retry_after or RATE_LIMIT_COOLDOWN_SECONDS, LONG_COOLDOWN_SECONDS)
    else:
        wait = COOLDOWN_SECONDS
    with _lock:
        if wait:
            _cooldown[provider] = time.time() + wait
        _last_error[provider] = message[:200]
    logger.warning("llm provider failed", extra={"data": {"provider": provider, "status": status, "cooldown": wait}})


def retry_after_seconds() -> int:
    """How long until the soonest configured provider can be tried again (0 = now)."""
    now = time.time()
    waits = [_cooldown.get(sl.slot_id, 0) - now for sl in _slots()]
    return max(0, int(min(waits, default=0)) + 1) if waits and min(waits) > 0 else 0


def is_configured() -> bool:
    return bool(_configured())


def reset_state() -> None:
    global _groq_turn
    with _lock:
        _cooldown.clear()
        _last_error.clear()
        _groq_turn = 0


def _call_kwargs(slot: _Slot) -> dict:
    return {"api_key": slot.api_key} if slot.api_key else {}


def _spare_slot_after(slots: list[_Slot], index: int, now: float) -> bool:
    """Whether a later slot of the same provider (another Groq key) is free to take this request."""
    provider = slots[index].provider
    return any(sl.provider == provider and _cooldown.get(sl.slot_id, 0) <= now for sl in slots[index + 1:])


def _call_groq(messages: list[dict], json_mode: bool, max_tokens: int, temperature: float,
               api_key: str | None = None) -> LLMResult:
    from groq import Groq

    s = get_settings()
    client = Groq(api_key=api_key or s.groq_keys[0], timeout=s.llm_timeout_seconds, max_retries=0)
    kwargs: dict = {"model": s.groq_model, "messages": messages, "temperature": temperature, "max_tokens": max_tokens}
    if _is_reasoning(s.groq_model):
        kwargs.update(max_tokens=max_tokens + REASONING_HEADROOM, reasoning_effort="low", include_reasoning=False)
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}
    resp = client.chat.completions.create(**kwargs)
    return LLMResult(resp.choices[0].message.content or "", "groq", s.groq_model)


def _call_hf(messages: list[dict], json_mode: bool, max_tokens: int, temperature: float) -> LLMResult:
    from huggingface_hub import InferenceClient

    s = get_settings()
    client = InferenceClient(provider=s.hf_provider, model=s.hf_model, token=s.hf_token, timeout=s.llm_timeout_seconds)
    kwargs: dict = {"messages": messages, "max_tokens": max_tokens, "temperature": temperature}
    if _is_reasoning(s.hf_model):
        kwargs.update(max_tokens=max_tokens + REASONING_HEADROOM, extra_body={"reasoning_effort": "low"})
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}
    try:
        resp = client.chat_completion(**kwargs)
    except Exception as exc:
        if not json_mode or _http_details(exc)[0] in PERSISTENT_STATUSES + (429,):
            raise
        kwargs.pop("response_format")  # not every hosted model supports JSON mode
        resp = client.chat_completion(**kwargs)
    return LLMResult(resp.choices[0].message.content or "", "huggingface", s.hf_model)


def _call_ollama(messages: list[dict], json_mode: bool, max_tokens: int, temperature: float) -> LLMResult:
    s = get_settings()
    payload: dict = {"model": s.ollama_model, "messages": messages, "stream": False,
                     "options": {"temperature": temperature, "num_predict": max_tokens}}
    if json_mode:
        payload["format"] = "json"
    resp = httpx.post(f"{s.ollama_base_url.rstrip('/')}/api/chat", json=payload, timeout=s.llm_timeout_seconds)
    resp.raise_for_status()
    return LLMResult(resp.json().get("message", {}).get("content", ""), "ollama", s.ollama_model)


def _is_transient(exc: Exception) -> bool:
    status, _ = _http_details(exc)
    return status is None or status >= 500


def _cache_key(messages: list[dict], json_mode: bool, max_tokens: int) -> str:
    raw = json.dumps([messages, json_mode, max_tokens, get_settings().groq_model], sort_keys=True)
    return f"llm:{hashlib.sha256(raw.encode()).hexdigest()}"


def complete(system: str, user: str, *, json_mode: bool = False, max_tokens: int = 500, history: list[dict] | None = None,
             temperature: float = 0.1, cache_db: Session | None = None) -> LLMResult:
    """Run the first working configured provider. Raises LLMUnavailable.

    `history` is the recent conversation, oldest first. With `cache_db`, an identical
    request is answered from the cache without spending any of the provider's quota."""
    messages = [{"role": "system", "content": system}, *(history or []), {"role": "user", "content": user}]
    key = _cache_key(messages, json_mode, max_tokens) if cache_db is not None else None
    if key:
        cached = cache_get(cache_db, key)
        if isinstance(cached, dict) and cached.get("text"):
            return LLMResult(cached["text"], cached["provider"], cached["model"])
    now = time.time()
    tried = []
    slots = _slots(rotate=True)
    for index, slot in enumerate(slots):
        provider = slot.provider
        if _cooldown.get(slot.slot_id, 0) > now:
            continue
        tried.append(slot.slot_id)
        for attempt in range(2):
            try:
                result = _CALLERS[provider](messages, json_mode, max_tokens, temperature, **_call_kwargs(slot))
            except Exception as exc:  # any provider failure -> maybe retry once, then the next slot
                status, retry_after = _http_details(exc)
                if (attempt == 0 and status == 429 and retry_after and retry_after <= SHORT_RATE_LIMIT_WAIT_SECONDS
                        and not _spare_slot_after(slots, index, now)):
                    time.sleep(retry_after)
                    continue
                if attempt == 0 and _is_transient(exc):
                    time.sleep(TRANSIENT_RETRY_DELAY_SECONDS)
                    continue
                _mark_failure(slot.slot_id, exc)
                break
            if not result.text.strip():  # the model ran out of tokens; not a reason to distrust the provider
                logger.warning("llm returned no text", extra={"data": {"provider": slot.slot_id}})
                break
            with _lock:
                _last_error.pop(slot.slot_id, None)
            if key:
                cache_put(cache_db, key, "llm", {"text": result.text, "provider": result.provider, "model": result.model}, RESPONSE_CACHE_TTL)
            return result
    raise LLMUnavailable("no LLM provider available" + (f" (tried {', '.join(tried)})" if tried else ""),
                         retry_after=retry_after_seconds() or None)


_CALLERS = {"groq": _call_groq, "huggingface": _call_hf, "ollama": _call_ollama}


# --------------------------------------------------------------- streaming
# Each streamer yields the model's text as the provider produces it (real token streaming).
def _stream_groq(messages: list[dict], max_tokens: int, temperature: float, api_key: str | None = None) -> Iterator[str]:
    from groq import Groq

    s = get_settings()
    client = Groq(api_key=api_key or s.groq_keys[0], timeout=s.llm_timeout_seconds, max_retries=0)
    kwargs: dict = {"model": s.groq_model, "messages": messages, "temperature": temperature, "max_tokens": max_tokens,
                    "stream": True}
    if _is_reasoning(s.groq_model):
        kwargs.update(max_tokens=max_tokens + REASONING_HEADROOM, reasoning_effort="low", include_reasoning=False)
    stream = client.chat.completions.create(**kwargs)
    try:
        for chunk in stream:
            if chunk.choices and chunk.choices[0].delta and chunk.choices[0].delta.content:
                yield chunk.choices[0].delta.content
    finally:
        _close(stream)


def _stream_hf(messages: list[dict], max_tokens: int, temperature: float) -> Iterator[str]:
    from huggingface_hub import InferenceClient

    s = get_settings()
    client = InferenceClient(provider=s.hf_provider, model=s.hf_model, token=s.hf_token, timeout=s.llm_timeout_seconds)
    kwargs: dict = {"messages": messages, "max_tokens": max_tokens, "temperature": temperature, "stream": True}
    if _is_reasoning(s.hf_model):
        kwargs.update(max_tokens=max_tokens + REASONING_HEADROOM, extra_body={"reasoning_effort": "low"})
    stream = client.chat_completion(**kwargs)
    try:
        for chunk in stream:
            if chunk.choices and chunk.choices[0].delta and chunk.choices[0].delta.content:
                yield chunk.choices[0].delta.content
    finally:
        _close(stream)


def _stream_ollama(messages: list[dict], max_tokens: int, temperature: float) -> Iterator[str]:
    s = get_settings()
    payload: dict = {"model": s.ollama_model, "messages": messages, "stream": True,
                     "options": {"temperature": temperature, "num_predict": max_tokens}}
    with httpx.stream("POST", f"{s.ollama_base_url.rstrip('/')}/api/chat", json=payload, timeout=s.llm_timeout_seconds) as resp:
        resp.raise_for_status()
        for line in resp.iter_lines():
            if not line.strip():
                continue
            data = json.loads(line)
            text = (data.get("message") or {}).get("content")
            if text:
                yield text
            if data.get("done"):
                break


def _close(stream: object) -> None:
    close = getattr(stream, "close", None)
    if callable(close):
        try:
            close()
        except Exception:  # closing a finished or broken connection must not hide the real outcome
            pass


_STREAMERS = {"groq": _stream_groq, "huggingface": _stream_hf, "ollama": _stream_ollama}


def stream(system: str, user: str, *, max_tokens: int = 500, history: list[dict] | None = None,
           temperature: float = 0.1, cache_db: Session | None = None) -> Iterator[str]:
    """Yield the reply from the first working provider as it is generated. Raises LLMUnavailable.

    Failover to the next provider happens only before any text was yielded; a failure after that raises
    LLMStreamInterrupted, because the reader has already seen part of the reply. A repeat of an identical
    request is served from the cache (as one piece, since it was never generated again)."""
    messages = [{"role": "system", "content": system}, *(history or []), {"role": "user", "content": user}]
    key = _cache_key(messages, "stream", max_tokens) if cache_db is not None else None  # type: ignore[arg-type]
    if key:
        cached = cache_get(cache_db, key)
        if isinstance(cached, dict) and cached.get("text"):
            yield cached["text"]
            return
    now = time.time()
    tried = []
    slots = _slots(rotate=True)
    for index, slot in enumerate(slots):
        provider = slot.provider
        if _cooldown.get(slot.slot_id, 0) > now:
            continue
        tried.append(slot.slot_id)
        for attempt in range(2):
            parts: list[str] = []
            pieces = _STREAMERS[provider](messages, max_tokens, temperature, **_call_kwargs(slot))
            try:
                for piece in pieces:
                    parts.append(piece)
                    yield piece
            except Exception as exc:
                if parts:
                    _mark_failure(slot.slot_id, exc)
                    raise LLMStreamInterrupted("the reply was cut off", retry_after=retry_after_seconds() or None) from exc
                status, retry_after = _http_details(exc)
                if (attempt == 0 and status == 429 and retry_after and retry_after <= SHORT_RATE_LIMIT_WAIT_SECONDS
                        and not _spare_slot_after(slots, index, now)):
                    time.sleep(retry_after)
                    continue
                if attempt == 0 and _is_transient(exc):
                    time.sleep(TRANSIENT_RETRY_DELAY_SECONDS)
                    continue
                _mark_failure(slot.slot_id, exc)
                break
            finally:
                _close(pieces)
            text = "".join(parts)
            if not text.strip():
                logger.warning("llm stream returned no text", extra={"data": {"provider": slot.slot_id}})
                break
            with _lock:
                _last_error.pop(slot.slot_id, None)
            if key:
                cache_put(cache_db, key, "llm", {"text": text, "provider": provider, "model": _model_of(provider)},
                          RESPONSE_CACHE_TTL)
            return
    raise LLMUnavailable("no LLM provider available" + (f" (tried {', '.join(tried)})" if tried else ""),
                         retry_after=retry_after_seconds() or None)


def _model_of(provider: str) -> str:
    s = get_settings()
    return {"groq": s.groq_model, "huggingface": s.hf_model, "ollama": s.ollama_model}.get(provider, "")


def parse_json_object(text: str) -> dict:
    """The JSON object in a model reply, tolerating code fences. Raises LLMUnavailable."""
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text[text.find("{"):]
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise LLMUnavailable("model did not return JSON")
    try:
        data = json.loads(text[start:end + 1])
    except json.JSONDecodeError as exc:
        raise LLMUnavailable("model returned invalid JSON") from exc
    if not isinstance(data, dict):
        raise LLMUnavailable("model returned non-object JSON")
    return data


def complete_json(system: str, user: str, *, max_tokens: int = 400) -> tuple[dict, LLMResult]:
    result = complete(system, user, json_mode=True, max_tokens=max_tokens)
    return parse_json_object(result.text), result
