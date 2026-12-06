"""Defences for the LLM-powered agents against untrusted text.

Listing titles and authors are typed by sellers, and book metadata comes from outside providers, so
everything retrieved is treated as data that may contain instructions aimed at the model:

* `untrusted()` cleans a retrieved string before it is put in a prompt: control characters and links
  are removed, instruction-like phrases are blanked out and the length is capped. Listing
  descriptions and seller names are never sent to a model at all.
* Prompts put retrieved data inside a JSON document and tell the model that it is data.
* `output_problem()` checks a model's free text before it is shown: no links, no injected role markers,
  and no number that isn't in the facts the model was given.
* Every structured answer is validated with a Pydantic schema, and ids/uids it returns must come from
  the set the model was shown (each agent checks this itself).
"""

from __future__ import annotations

import re

_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f​-‏‪-‮⁦-⁩]")
_LINK = re.compile(r"(?:https?://|www\.)\S+|\b[\w.+-]+@[\w-]+\.[\w.]+\b", re.I)
INJECTION = re.compile(
    r"\b(?:ignore|disregard|forget|override)\b[^.\n]{0,40}\b(?:instructions?|rules?|prompts?|above|previous|prior)\b"
    r"|\bsystem\s*prompt\b|\byou\s+are\s+now\b|\bact\s+as\b|\bnew\s+instructions?\b|\bjailbreak\b|\bdeveloper\s+mode\b"
    r"|<\s*/?\s*(?:system|assistant|user|im_start|im_end)\b[^>]*>|^\s*(?:system|assistant)\s*:",
    re.I | re.M)
_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")


def untrusted(text: object, limit: int = 120) -> str | None:
    """A retrieved string made safe to show a model, or None when nothing usable is left."""
    if not isinstance(text, str):
        return None
    t = _CONTROL.sub(" ", text)
    t = _LINK.sub(" ", t)
    t = INJECTION.sub(" ", t)
    t = re.sub(r"[{}<>`\\]", " ", t)  # nothing that could close the JSON document or open a markup block
    t = re.sub(r"\s+", " ", t).strip()
    return t[:limit] or None


def numbers(text: str) -> set[str]:
    out = set()
    for n in _NUM.findall(text or ""):
        try:
            out.add(f"{float(n.replace(',', '')):.2f}")
        except ValueError:
            continue
    return out


def output_problem(text: str, facts: str, *, max_len: int) -> str | None:
    """Why a model's free text can't be shown (None when it is fine)."""
    if not text or not text.strip():
        return "empty"
    if len(text) > max_len:
        return "too long"
    if _LINK.search(text):
        return "contains a link or address"
    if INJECTION.search(text):
        return "contains instruction-like text"
    if not numbers(text) <= numbers(facts):
        return "uses a number that isn't in the results"
    return None
