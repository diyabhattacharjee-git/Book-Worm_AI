"""The assistant's bookshelf tools: what is on the reader's own shelf, and changing it when asked.

* The reader is always the logged-in user the API resolved from the session cookie. The message, the
  model and the client-supplied context can never name another account.
* Requests are recognised by rules and run deterministically; the model never performs a write.
* A reply says something changed only after the database commit succeeded.
* When a request could mean more than one book, the reader is asked which one and nothing changes until
  they answer. The open question is remembered in the conversation context under "pending".
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.core.languages import language_in_text, language_name
from app.core.text import normalize_title, similarity
from app.models.book import Book
from app.models.user import User
from app.repositories.books import find_by_title, get_books, summaries
from app.services import bookshelf as shelf
from app.services.catalogue import find_or_add_by_title

logger = logging.getLogger("bookworm.assistant.shelf")
WRITE_FAILED = ("I couldn't update your bookshelf just now, so nothing has changed. Please try again in a moment.")

SHOW_LIMIT = 12
RECENT_LIMIT = 5
CHOICES_LIMIT = 4
SIMILAR_SEEDS = 8
SIMILAR_RESULTS = 6
CONTEXT_SHELF_BOOKS = 30
CATALOGUE_STRONG_MATCH = 0.92
SHELF_MATCH = 0.82

SHELF_NOUN = r"(?:book\s?shelf|bookcase|shelf|shelves|wish\s?list|reading\s+list|to-?read\s+list|tbr|library|collection)"
_MY_SHELF = rf"\bmy\s+(?:[\w-]+\s+){{0,2}}?{SHELF_NOUN}\b"
OWN = re.compile(
    rf"{_MY_SHELF}|\bmy\s+(?:[\w-]+\s+)?books\b"
    r"|\bbooks?\s+(?:that\s+)?i(?:'ve|\s+have)?\s+(?:already\s+)?(?:added|saved|shelved|own|have|got|read|finished)\b"
    r"|\bbooks?\s+(?:do|did)\s+i\s+(?:own|have|read|finish)\b"
    r"|\b(?:have|did)\s+i\s+(?:already\s+)?(?:read|add|added|save|saved|shelve|shelved|finish|finished)\b"
    r"|\b(?:i'?m|i\s+am|am\s+i)\s+(?:currently\s+)?reading\b(?!\s+(?:about|a|an|the)\b)", re.I)
HAS_SHELF_NOUN = re.compile(_MY_SHELF + rf"|\b(?:from|off|on|in|to)\s+(?:the\s+)?{SHELF_NOUN}\b", re.I)

_SIMILAR = re.compile(
    r"\b(?:similar\s+to|like|based\s+on|matching|that\s+match|in\s+the\s+style\s+of|go\s+with)\s+"
    r"(?:(?:the\s+)?(?:ones|books|titles)\s+|what(?:'s|\s+is|\s+are)\s+)?(?:(?:on|in)\s+)?"
    rf"my\s+(?:[\w-]+\s+)?(?:{SHELF_NOUN}|books)\b", re.I)
_TARGETS = r"currently[\s-]reading|reading|read|finished|done|completed|want[\s-]to[\s-]read|to[\s-]read|wish\s?list|abandoned|did\s+not\s+finish|dnf|unfinished"
_STATUS_CMD = re.compile(
    rf"\b(?:mark|move|set|change|update|switch|flag)\s+(?P<obj>.+?)\s+(?:as|to|into|under)\s+(?:my\s+|the\s+|a\s+)?(?P<target>{_TARGETS})\b", re.I)
_ADD_CMD = re.compile(
    r"\b(?:add|save|put|place|keep|shelve)\s+(?P<obj>.+?)\s+(?:to|on|onto|in|into|under)\s+(?:my\s+|the\s+)?"
    rf"(?P<target>(?:[\w'-]+\s+){{0,3}}?(?:{SHELF_NOUN}|list|pile|want[\s-]to[\s-]read|to[\s-]read|currently[\s-]reading))\b", re.I)
# "add X" / "can you add X and Y also" with no shelf named: in the reading assistant that means the bookshelf.
_BARE_ADD = re.compile(r"^\W*(?:please\s+)?(?:(?:can|could|would|will)\s+you\s+(?:please\s+)?)?(?:also\s+)?(?:add|shelve)\s+"
                       r"(?P<obj>.+?)\s*[.!?]*$", re.I)
_NOT_A_BOOK_OBJ = re.compile(r"\b(?:to|into|onto|in|on)\s+(?:my|the|a|this)\b|^(?:more|some|another|a\s+few|something|"
                             r"anything|a\s+book|books|it\s+to)\b", re.I)
MAX_TITLES_PER_REQUEST = 6
_REMOVE_CMD = re.compile(
    rf"\b(?:remove|delete|drop|clear)\s+(?P<obj>.+?)(?:\s+(?:from|off|out\s+of)\s+(?:my\s+|the\s+)?(?:[\w-]+\s+)?{SHELF_NOUN})?\s*[.!?]*$", re.I)
_TAKE_OFF_CMD = re.compile(rf"\btake\s+(?P<obj>.+?)\s+(?:off|out\s+of)\s+(?:my\s+|the\s+)?(?:[\w-]+\s+)?{SHELF_NOUN}\b", re.I)
_CHECK_CMDS = (
    re.compile(rf"^\W*(?:please\s+)?(?:do|did)\s+i\s+(?:already\s+|still\s+)?(?P<verb>own|have|got)\s+(?P<obj>.+?)"
               rf"(?:\s+(?:on|in)\s+my\s+(?:[\w-]+\s+)?{SHELF_NOUN})?(?:\s+already)?\s*\??\s*$", re.I),
    re.compile(rf"\b(?:is|are)\s+(?P<obj>.+?)\s+(?:already\s+)?(?:on|in)\s+my\s+(?:[\w-]+\s+)?{SHELF_NOUN}\b", re.I),
    re.compile(rf"\bhave\s+i\s+(?:already\s+)?(?:added|saved|shelved)\s+(?P<obj>.+?)"
               rf"(?:\s+(?:to|on|in)\s+my\s+(?:[\w-]+\s+)?{SHELF_NOUN})?\s*\??\s*$", re.I),
)
_FILLER = re.compile(r"^(?:currently|there|all|still|now|right\s+now|already|actually|really)$", re.I)
_SHOW_VERB = re.compile(r"\b(?:what(?:'s|\s+is|\s+are)?|which|show|list|see|display|tell\s+me|view|open|give\s+me|anything|any)\b", re.I)
_NOT_A_LISTING = re.compile(r"\b(?:recommend|suggest|should\s+i|next|similar|like|why|how\s+(?:long|good))\b", re.I)
# "How many books have I read this year?" needs dates the counts don't use: left to the model with the shelf.
_TIMEFRAME = re.compile(r"\b(?:this|last|next)\s+(?:year|month|week)\b|\bin\s+(?:19|20)\d\d\b|\bsince\b", re.I)
_RECENT = re.compile(r"\b(?:recent(?:ly)?|latest|newest|just\s+added|last\s+(?:few\s+|\d+\s+)?(?:books?\s+)?(?:i\s+)?added)\b", re.I)
_FILTERS = (
    ("reading", re.compile(r"\b(?:currently\s+reading|reading\s+now|in\s+progress|am\s+i\s+(?:currently\s+)?reading|i(?:'m|\s+am)\s+(?:currently\s+)?reading)\b", re.I)),
    ("want_to_read", re.compile(r"\b(?:wish\s?list|want[\s-]to[\s-]read|to[\s-]read|tbr)\b", re.I)),
    ("read", re.compile(r"\b(?:have\s+i\s+(?:already\s+)?(?:read|finished)|books?\s+i(?:'ve|\s+have)\s+(?:already\s+)?(?:read|finished)|finished|already\s+read)\b", re.I)),
    ("abandoned", re.compile(r"\b(?:abandoned|did\s+not\s+finish|didn'?t\s+finish|dnf|gave\s+up)\b", re.I)),
)

REFERENCE = re.compile(
    r"^(?:it|this|that|these|those|them|both(?:\s+of\s+them)?|(?:this|that|the)\s+(?:one|book|title|novel)"
    r"|(?:the\s+)?(?:first|second|third|fourth|fifth|last|top|1st|2nd|3rd|4th|5th)(?:\s+(?:one|book|title))?"
    r"|(?:book\s+|number\s+|no\.?\s*)?#?\d)$", re.I)
_ORDINALS = {"first": 0, "1st": 0, "top": 0, "second": 1, "2nd": 1, "third": 2, "3rd": 2, "fourth": 3, "4th": 3,
             "fifth": 4, "5th": 4, "last": -1}
_CANCEL = re.compile(r"^\W*(?:no|nope|none(?:\s+of\s+(?:them|those))?|cancel|never\s*mind|forget\s+it|stop)\W*$", re.I)
_YES = re.compile(r"^\W*(?:yes|yeah|yep|yup|sure|ok(?:ay)?|please\s+do|go\s+ahead|do\s+it|add\s+it|that\s+one)\W*$", re.I)


@dataclass
class ShelfRequest:
    action: str  # show | count | check | add | remove | status | similar
    obj: str | None = None
    status: str | None = None  # target status (add/status) or filter (show/count)
    language: str | None = None
    recent: bool = False
    explicit: bool = True  # False when only the wording suggests the shelf (e.g. "do I have Dune?")


def _target_status(target: str) -> str | None:
    t = target.lower()
    if re.search(r"currently[\s-]reading|reading\s+now|in\s+progress", t):
        return "reading"
    if re.search(r"abandon|did\s+not\s+finish|dnf|unfinished|gave\s+up", t):
        return "abandoned"
    if re.search(r"want[\s-]to[\s-]read|to[\s-]?read|wish\s?list|reading\s+list|tbr|later", t):
        return "want_to_read"
    if re.search(r"\breading\b", t):
        return "reading"
    if re.search(r"\bread\b|finished|done|completed", t):
        return "read"
    return None


def _filter_status(message: str) -> str | None:
    for status, pattern in _FILTERS:
        if pattern.search(message):
            return status
    return None


def _clean_obj(obj: str) -> str:
    obj = obj.strip().strip("\"'“”‘’").strip()
    obj = re.sub(r"^(?:both\s+|also\s+)?(?:the\s+(?:book|novel)s?\s+|books?\s+)", "", obj, flags=re.I)
    obj = re.sub(r"(?:\s+(?:please|for me|now|also|too|as well))+$", "", obj, flags=re.I)
    return obj.strip("\"'“”‘’ ,.").strip()


def detect(message: str) -> ShelfRequest | None:
    """What the reader wants done with their shelf, if anything (rules only)."""
    m = message.strip()
    if _SIMILAR.search(m):
        return ShelfRequest("similar")
    if hit := _STATUS_CMD.search(m):
        status = _target_status(hit.group("target"))
        if status:
            return ShelfRequest("status", obj=_clean_obj(hit.group("obj")), status=status)
    if hit := _ADD_CMD.search(m):
        return ShelfRequest("add", obj=_clean_obj(hit.group("obj")), status=_target_status(hit.group("target")) or "want_to_read")
    if (hit := _BARE_ADD.match(m)) and not _NOT_A_BOOK_OBJ.search(hit.group("obj")) and _clean_obj(hit.group("obj")):
        return ShelfRequest("add", obj=_clean_obj(hit.group("obj")), status="want_to_read")
    if hit := (_TAKE_OFF_CMD.search(m) or _REMOVE_CMD.search(m)):
        obj = _clean_obj(hit.group("obj"))
        if HAS_SHELF_NOUN.search(m) or REFERENCE.match(obj):
            return ShelfRequest("remove", obj=obj)
    owns = OWN.search(m)
    language = language_in_text(m) or _language_word(m)
    if re.search(r"\bhow\s+many\b", m, re.I) and owns and not _TIMEFRAME.search(m):
        return ShelfRequest("count", status=_filter_status(m), language=language)
    for pattern in _CHECK_CMDS:
        if hit := pattern.search(m):
            obj = _clean_obj(hit.group("obj"))
            if _FILLER.match(obj) or re.match(r"^\W*(?:what|which|how)\b", m, re.I):
                continue  # "what books are currently in my shelf?" lists the shelf; it isn't asking about a book
            if re.match(r"^(?:any|some|many|books?|anything|novels?)\b", obj, re.I):
                return ShelfRequest("show", status=_filter_status(m), language=language) if owns or language else None
            explicit = bool(HAS_SHELF_NOUN.search(m) or REFERENCE.match(obj) or (hit.groupdict().get("verb") or "").lower() == "own")
            if not explicit and re.match(r"^(?:to|time|enough|a\s+chance|any\s+idea|an?\s+)", obj, re.I):
                return None
            return ShelfRequest("check", obj=obj, explicit=explicit)
    if owns and _SHOW_VERB.search(m) and not _NOT_A_LISTING.search(m):
        return ShelfRequest("show", status=_filter_status(m), language=language, recent=bool(_RECENT.search(m)))
    if owns and _RECENT.search(m) and not _NOT_A_LISTING.search(m):
        return ShelfRequest("show", status=_filter_status(m), language=language, recent=True)
    return None


def _language_word(message: str) -> str | None:
    """"my Hindi books" / "Bengali ones on my shelf": a language name right before books/ones."""
    from app.core.languages import LANGUAGE_CODES

    hit = re.search(r"\b(\w+)\s+(?:books?|ones|titles|novels)\b", message, re.I)
    return LANGUAGE_CODES.get(hit.group(1).lower()) if hit else None


def mentions_own_books(message: str) -> bool:
    """True when the model should see the reader's shelf to answer (e.g. "what should I read next from my shelf?")."""
    return bool(OWN.search(message) or re.search(r"\b(?:i\s+(?:own|have\s+read)|already\s+read)\b", message, re.I))


# ----------------------------------------------------------------- helpers
def _cards(db: Session, books: list[Book], why: dict[int, str] | None = None) -> dict:
    return {"type": "books", "items": [{"book": s.model_dump(), "why": (why or {}).get(s.id)} for s in summaries(db, books)]}


def _q(title: str) -> str:
    return f"“{title}”"


def _names(books: list[Book]) -> str:
    titles = [_q(b.title) for b in books]
    return titles[0] if len(titles) == 1 else ", ".join(titles[:-1]) + " and " + titles[-1]


def _split_author(obj: str) -> tuple[str, str | None]:
    hit = re.match(r"^(?P<title>.+?)\s+(?:by|from)\s+(?P<author>[^,]+?)$", obj, re.I)
    return (hit.group("title").strip(), hit.group("author").strip()) if hit else (obj, None)


def _from_context(obj: str, ctx: dict) -> tuple[list[int], bool]:
    """Ids a reference such as "the second one" or "it" points to. Returns (ids, ambiguous)."""
    ids = [i for i in ctx.get("last_book_ids", []) if isinstance(i, int)]
    low = obj.lower()
    if not ids:
        return [], False
    if hit := re.search(r"\b(first|second|third|fourth|fifth|last|top|1st|2nd|3rd|4th|5th)\b", low):
        index = _ORDINALS[hit.group(1)]
        return ([ids[index]] if -len(ids) <= index < len(ids) else []), False
    if hit := re.search(r"#?(\d)\b", low):
        index = int(hit.group(1)) - 1
        return ([ids[index]] if 0 <= index < len(ids) else []), False
    if re.search(r"\b(these|those|them|both)\b", low):
        return ids[:CHOICES_LIMIT], False
    # "it" / "this" / "that book": clear only when one book is under discussion.
    return (ids[:1], False) if len(ids) == 1 else (ids[:CHOICES_LIMIT], True)


def _match_on_shelf(entries: list, title: str, author: str | None) -> list:
    nt = normalize_title(title)
    scored = []
    for e in entries:
        score = similarity(title, e.book.title)
        if nt and len(nt) >= 4 and nt in normalize_title(e.book.title):
            score = max(score, 0.9)
        if author and author.split()[-1].lower() in " ".join(e.book.author_names).lower():
            score += 0.05
        if score >= SHELF_MATCH:
            scored.append((score, e))
    scored.sort(key=lambda x: x[0], reverse=True)
    if len(scored) > 1 and scored[0][0] - scored[1][0] >= 0.1:
        return [scored[0][1]]
    return [e for _, e in scored]


def _catalogue_candidates(db: Session, title: str, author: str | None) -> list[Book]:
    """Catalogue books that are clearly the named title (several only if they really differ, e.g. two authors)."""
    matches = [b for b, score in find_by_title(db, title, author, limit=6) if score >= CATALOGUE_STRONG_MATCH]
    if author:
        last = author.split()[-1].lower()
        by_author = [b for b in matches if last in " ".join(b.author_names).lower()]
        matches = by_author or matches
    exact = [b for b in matches if normalize_title(b.title) == normalize_title(title)]
    return exact or matches


def _ask_which(books: list[Book], action: str, status: str | None, ctx: dict) -> tuple[str, list[dict], list[Book]]:
    ctx["pending"] = {"action": action, "status": status, "book_ids": [b.id for b in books[:CHOICES_LIMIT]]}
    ctx["last_book_ids"] = [b.id for b in books[:CHOICES_LIMIT]]
    verb = {"add": "add", "remove": "remove", "status": "update", "check": "check"}[action]
    return (f"I found more than one book that could be the one you mean. Which should I {verb}? You can say "
            "“the first one”, “the second one”, or the author’s name.", [], books[:CHOICES_LIMIT])


# ------------------------------------------------------------------ tools
def show(db: Session, user: User, req: ShelfRequest, ctx: dict) -> tuple[str, list[dict]]:
    limit = RECENT_LIMIT if req.recent else SHOW_LIMIT
    entries = shelf.list_entries(db, user.id, status=req.status, language=req.language, recent=req.recent, limit=limit)
    counts = shelf.status_counts(db, user.id, language=req.language)
    total = sum(counts.values()) if req.status is None else counts.get(req.status, 0)
    what = _describe_scope(req)
    if not entries:
        ctx["last_book_ids"] = []
        if req.status or req.language:
            return f"You don't have any {what} on your bookshelf right now.", []
        return ("Your bookshelf is empty at the moment, which means there's plenty to look forward to. You can ask me to "
                "add a book, for example “add Atomic Habits to my bookshelf”."), []
    books = [e.book for e in entries]
    ctx["last_book_ids"] = [b.id for b in books]
    why = {e.book_id: shelf.STATUS_LABELS[e.status] for e in entries}
    if req.recent:
        lead = f"Here {'is the book' if len(books) == 1 else f'are the {len(books)} books'} you added most recently"
    elif total > len(books):
        lead = f"You have {total} {what} on your bookshelf. Here are {len(books)} of them, starting with what you're reading"
    else:
        lead = f"You have {total} {what if total != 1 else what.rstrip('s')} on your bookshelf"
    breakdown = _breakdown(counts) if req.status is None and not req.recent else ""
    return f"{lead}{breakdown}:", [_cards(db, books, why)]


def _describe_scope(req: ShelfRequest) -> str:
    words = []
    if req.language:
        words.append(language_name(req.language))
    noun = "books"
    if req.status == "reading":
        return " ".join([*words, "books you're currently reading"])
    if req.status == "want_to_read":
        return " ".join([*words, "books on your want-to-read list"])
    if req.status == "read":
        return " ".join([*words, "books you've read"])
    if req.status == "abandoned":
        return " ".join([*words, "books you didn't finish"])
    return " ".join([*words, noun])


def _breakdown(counts: dict[str, int]) -> str:
    parts = [f"{counts[s]} {shelf.STATUS_LABELS[s].lower()}" for s in ("reading", "want_to_read", "read", "abandoned") if counts.get(s)]
    return f" ({', '.join(parts)})" if len(parts) > 1 else ""


def count(db: Session, user: User, req: ShelfRequest, ctx: dict) -> tuple[str, list[dict]]:
    counts = shelf.status_counts(db, user.id, language=req.language)
    n = counts.get(req.status, 0) if req.status else sum(counts.values())
    what = _describe_scope(req)
    if n == 0:
        return f"You don't have any {what} on your bookshelf yet.", []
    noun = what if n != 1 else what.replace("books", "book", 1)
    return f"You have {n} {noun} on your bookshelf{_breakdown(counts) if not req.status else ''}.", []


def check(db: Session, user: User, req: ShelfRequest, ctx: dict) -> tuple[str, list[dict]] | None:
    obj = req.obj or ""
    entries = shelf.list_entries(db, user.id)
    if REFERENCE.match(obj):
        ids, ambiguous = _from_context(obj, ctx)
        if not ids:
            return "Which book do you mean? Tell me its title and I'll check your bookshelf.", []
        if ambiguous:
            text, payloads, books = _ask_which(get_books(db, ids), "check", None, ctx)
            return text, [_cards(db, books)]
        books = get_books(db, ids)
    else:
        title, author = _split_author(obj)
        on_shelf = _match_on_shelf(entries, title, author)
        if on_shelf:
            books = [e.book for e in on_shelf[:CHOICES_LIMIT]]
        else:
            books = _catalogue_candidates(db, title, author)[:1]
            if not books:
                if not req.explicit:
                    return None  # "do I have time to…" isn't about the shelf; let the model answer
                return f"No, nothing called {_q(title)} is on your bookshelf.", []
    by_book = {e.book_id: e for e in entries}
    ctx["last_book_ids"] = [b.id for b in books]
    ctx.pop("pending", None)
    found = [b for b in books if b.id in by_book]
    missing = [b for b in books if b.id not in by_book]
    lines = []
    for b in found:
        lines.append(f"Yes, {_q(b.title)} is on your bookshelf ({shelf.STATUS_LABELS[by_book[b.id].status]}).")
    for b in missing:
        lines.append(f"No, {_q(b.title)} isn't on your bookshelf yet. Would you like me to add it?")
    why = {b.id: shelf.STATUS_LABELS[by_book[b.id].status] for b in found}
    return " ".join(lines), [_cards(db, books, why)]


def _resolve_for_write(db: Session, user: User, req: ShelfRequest, ctx: dict, *, allow_lookup: bool
                       ) -> tuple[list[Book], str | None, bool]:
    """Books a write applies to. Returns (books, problem text, ambiguous)."""
    obj = req.obj or ""
    if not obj:
        return [], "Which book do you mean? Just tell me its title.", False
    if REFERENCE.match(obj):
        ids, ambiguous = _from_context(obj, ctx)
        if not ids:
            return [], "Which book do you mean? Tell me its title and I'll take care of it.", False
        return get_books(db, ids), None, ambiguous
    title, author = _split_author(obj)
    if req.action in ("remove", "status"):
        on_shelf = _match_on_shelf(shelf.list_entries(db, user.id), title, author)
        if on_shelf:
            return [e.book for e in on_shelf[:CHOICES_LIMIT]], None, len(on_shelf) > 1
        if req.action == "remove":
            return [], f"{_q(title)} isn't on your bookshelf, so there's nothing to remove.", False
    candidates = _catalogue_candidates(db, title, author)
    if len(candidates) > 1:
        return candidates[:CHOICES_LIMIT], None, True
    if candidates:
        return candidates, None, False
    if allow_lookup:
        try:
            book = find_or_add_by_title(db, title, author)
        except Exception:  # a provider outage must not break the chat
            db.rollback()
            logger.warning("live book lookup failed", exc_info=True)
            book = None
        if book:
            return [book], None, False
    who = f" by {author}" if author else ""
    return [], (f"I couldn't find a book called {_q(title)}{who}. Could you check the spelling, or add the author's "
                "name, for example “add Godaan by Premchand to my bookshelf”?"), False


def split_titles(db: Session, obj: str) -> list[str]:
    """"It Ends with Us, It Starts with Us and Chokher Bali" -> three titles. A title that itself contains
    "and" ("Pride and Prejudice") is kept whole when the catalogue knows it."""
    if not obj or REFERENCE.match(obj):
        return [obj] if obj else []
    out: list[str] = []
    for part in re.split(r"\s*(?:,|;|\s&\s|\band\s+also\b)\s*", obj):
        part = _clean_obj(re.sub(r"^(?:and|also)\s+", "", part.strip(), flags=re.I))
        if not part:
            continue
        if re.search(r"\s+and\s+", part, re.I) and not _catalogue_candidates(db, *_split_author(part)):
            out.extend(_clean_obj(x) for x in re.split(r"\s+and\s+(?!the\b|a\b|an\b|of\b)", part, flags=re.I) if _clean_obj(x))
        else:
            out.append(part)
    return list(dict.fromkeys(out))[:MAX_TITLES_PER_REQUEST]


def _add_several(db: Session, user: User, titles: list[str], status: str, ctx: dict) -> tuple[str, list[dict]]:
    books: list[Book] = []
    missing: list[str] = []
    unsure: list[str] = []
    for title in titles:
        found, problem, ambiguous = _resolve_for_write(db, user, ShelfRequest("add", obj=title, status=status), ctx,
                                                       allow_lookup=True)
        name = _split_author(title)[0]
        if problem or not found:
            missing.append(name)
        elif ambiguous:
            unsure.append(name)
        elif all(found[0].id != b.id for b in books):
            books.append(found[0])
    notes = []
    if missing:
        notes.append(f"I couldn't find {' or '.join(_q(t) for t in missing)}. Could you check the spelling, or add the "
                     "author's name?")
    if unsure:
        notes.append(f"More than one book is called {' or '.join(_q(t) for t in unsure)}; tell me the author and I'll add "
                     "the right one.")
    if not books:
        return " ".join(notes) or "Which books would you like me to add?", []
    text, payloads = _shelve(db, user, books, status, ctx)
    return " ".join([text, *notes]), payloads


def add(db: Session, user: User, req: ShelfRequest, ctx: dict) -> tuple[str, list[dict]]:
    titles = split_titles(db, req.obj or "")
    if len(titles) > 1:
        return _add_several(db, user, titles, req.status or "want_to_read", ctx)
    books, problem, ambiguous = _resolve_for_write(db, user, req, ctx, allow_lookup=True)
    if problem:
        return problem, []
    if ambiguous:
        text, _, options = _ask_which(books, "add", req.status, ctx)
        return text, [_cards(db, options)]
    return _shelve(db, user, books[:CHOICES_LIMIT], req.status or "want_to_read", ctx)


def _shelve(db: Session, user: User, books: list[Book], status: str, ctx: dict) -> tuple[str, list[dict]]:
    results = []
    try:
        for b in books:
            _entry, previous = shelf.shelve(db, user.id, b, status)
            results.append((b, previous))
        db.commit()  # only after this succeeds does the reply say it's done
    except Exception:
        db.rollback()
        logger.exception("shelving failed for user %s", user.id)
        return WRITE_FAILED, []
    ctx.pop("pending", None)
    ctx["last_book_ids"] = [b.id for b, _ in results]
    label = shelf.STATUS_LABELS[status]
    added = [b for b, prev in results if prev is None]
    moved = [(b, prev) for b, prev in results if prev is not None and prev != status]
    same = [b for b, prev in results if prev == status]
    parts = []
    if added:
        parts.append(f"Done! I've saved {_names(added)} to your bookshelf as {label}.")
    for b, prev in moved:
        parts.append(f"{_q(b.title)} was already on your bookshelf, so I've moved it from {shelf.STATUS_LABELS[prev]} to {label}.")
    if same:
        parts.append(f"{_names(same)} {'is' if len(same) == 1 else 'are'} already on your bookshelf as {label}, so nothing needed changing.")
    ids = [b.id for b, _ in results]
    return " ".join(parts), [_cards(db, [b for b, _ in results], {i: label for i in ids}),
                             {"type": "action", "action": "shelf", "status": status, "book_ids": ids}]


def remove(db: Session, user: User, req: ShelfRequest, ctx: dict) -> tuple[str, list[dict]]:
    books, problem, ambiguous = _resolve_for_write(db, user, req, ctx, allow_lookup=False)
    if problem:
        return problem, []
    if ambiguous:
        text, _, options = _ask_which(books, "remove", None, ctx)
        return text, [_cards(db, options)]
    return _unshelve(db, user, books, ctx)


def _unshelve(db: Session, user: User, books: list[Book], ctx: dict) -> tuple[str, list[dict]]:
    removed, absent = [], []
    try:
        for b in books:
            entry = shelf.find_entry(db, user.id, b.id)
            if entry is None:
                absent.append(b)
            else:
                shelf.unshelve(db, entry)
                removed.append(b)
        db.commit()
    except Exception:
        db.rollback()
        logger.exception("unshelving failed for user %s", user.id)
        return WRITE_FAILED, []
    ctx.pop("pending", None)
    ctx["last_book_ids"] = [b.id for b in books]
    parts = []
    if removed:
        parts.append(f"Done. I've removed {_names(removed)} from your bookshelf.")
    if absent:
        parts.append(f"{_names(absent)} {'wasn’t' if len(absent) == 1 else 'weren’t'} on your bookshelf, so there was nothing to remove.")
    return " ".join(parts), ([{"type": "action", "action": "unshelf", "book_ids": [b.id for b in removed]}] if removed else [])


def set_status(db: Session, user: User, req: ShelfRequest, ctx: dict) -> tuple[str, list[dict]]:
    books, problem, ambiguous = _resolve_for_write(db, user, req, ctx, allow_lookup=True)
    if problem:
        return problem, []
    if ambiguous:
        text, _, options = _ask_which(books, "status", req.status, ctx)
        return text, [_cards(db, options)]
    return _shelve(db, user, books[:CHOICES_LIMIT], req.status or "want_to_read", ctx)


def similar_to_shelf(db: Session, user: User, ctx: dict) -> tuple[str, list[dict]]:
    from app.recommender.service import similar_books

    entries = [e for e in shelf.list_entries(db, user.id) if e.status != "abandoned"][:SIMILAR_SEEDS]
    if not entries:
        return ("Your bookshelf is empty, so I don't have anything to go on yet. Add a few books you've enjoyed and I'll find "
                "more like them."), []
    owned = {e.book_id for e in shelf.list_entries(db, user.id)}
    scores: dict[int, float] = {}
    because: dict[int, tuple[float, str]] = {}
    for e in entries:
        for bid, score, _reason in similar_books(db, e.book_id, 10):
            if bid in owned:
                continue
            scores[bid] = scores.get(bid, 0.0) + score
            if score > because.get(bid, (0.0, ""))[0]:
                because[bid] = (score, e.book.title)
    best = sorted(scores, key=scores.__getitem__, reverse=True)[:SIMILAR_RESULTS]
    books = get_books(db, best)
    if not books:
        return "I couldn't find books close enough to the ones on your shelf just yet.", []
    ctx["last_book_ids"] = [b.id for b in books]
    why = {bid: f"Similar to {_q(because[bid][1])} on your shelf" for bid in best if bid in because}
    return "Based on the books on your shelf, I think you'd enjoy these:", [_cards(db, books, why)]


def run(db: Session, user: User | None, req: ShelfRequest, ctx: dict) -> tuple[str, list[dict]] | None:
    """Carry out a shelf request for the logged-in reader. None means "not a shelf request after all"."""
    if user is None:
        if req.action == "check" and not req.explicit:
            return None
        return "Please log in and I'll gladly look after your bookshelf with you.", []
    if req.action == "show":
        return show(db, user, req, ctx)
    if req.action == "count":
        return count(db, user, req, ctx)
    if req.action == "check":
        return check(db, user, req, ctx)
    if req.action == "add":
        return add(db, user, req, ctx)
    if req.action == "remove":
        return remove(db, user, req, ctx)
    if req.action == "status":
        return set_status(db, user, req, ctx)
    if req.action == "similar":
        return similar_to_shelf(db, user, ctx)
    return None


def resolve_pending(db: Session, user: User | None, message: str, ctx: dict) -> tuple[str, list[dict]] | None:
    """Finish a request that was waiting for the reader to pick a book. None if this message isn't a choice."""
    pending = ctx.get("pending")
    if not isinstance(pending, dict) or user is None:
        return None
    options = get_books(db, [i for i in pending.get("book_ids", []) if isinstance(i, int)][:CHOICES_LIMIT])
    action, status = pending.get("action"), pending.get("status")
    if not options or action not in ("add", "remove", "status", "check"):
        ctx.pop("pending", None)
        return None
    text = message.strip()
    if _CANCEL.match(text):
        ctx.pop("pending", None)
        return "No problem, I've left your bookshelf as it is.", []
    chosen: list[Book] = []
    low = text.lower()
    if _YES.match(text) and len(options) == 1:
        chosen = options
    elif hit := re.search(r"\b(first|second|third|fourth|fifth|last|top|1st|2nd|3rd|4th|5th)\b|^\W*#?(\d)\W*$", low):
        index = _ORDINALS[hit.group(1)] if hit.group(1) else int(hit.group(2)) - 1
        chosen = [options[index]] if -len(options) <= index < len(options) else []
    elif re.search(r"\b(both|all|them all|all of them)\b", low):
        chosen = options
    else:
        by_author = [b for b in options if any(n.split()[-1].lower() in low for n in b.author_names if n.split())]
        by_title = [b for b in options if similarity(text, b.title) >= 0.85]
        chosen = by_author if len(by_author) == 1 else by_title if len(by_title) == 1 else []
    if not chosen:
        if len(text) > 60 or detect(text):  # a new request, not an answer: drop the question
            ctx.pop("pending", None)
            return None
        return "Sorry, I didn't catch which one. Please say “the first one”, “the second one” or the author's name, or “cancel”.", []
    ctx.pop("pending", None)
    if action == "remove":
        return _unshelve(db, user, chosen, ctx)
    if action == "check":
        ctx["last_book_ids"] = [b.id for b in chosen]
        return check(db, user, ShelfRequest("check", obj="it"), ctx)
    return _shelve(db, user, chosen, status or "want_to_read", ctx)


def shelf_context(db: Session, user: User | None) -> list[dict]:
    """The reader's shelf for the model, when their question is about their own books."""
    if user is None:
        return []
    entries = shelf.list_entries(db, user.id, limit=CONTEXT_SHELF_BOOKS)
    return [{"title": e.book.title, "authors": e.book.author_names[:2], "status": shelf.STATUS_LABELS[e.status],
             "language": e.book.language, "added": e.created_at.date().isoformat() if e.created_at else None,
             "finished": e.finished_on.isoformat() if e.finished_on else None} for e in entries]
