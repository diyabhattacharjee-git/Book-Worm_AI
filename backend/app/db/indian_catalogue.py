"""Indian-language editions: the rules a record must meet, and importing the committed catalogue file.

`indian_catalogue.json` is built by `python -m app.db.build_indian_catalogue` from Google Books and Open
Library, and committed, so importing needs no network:  python -m app.cli import-indian-catalogue

Nothing in it is generated. Each record is one real edition as a source describes it, with that source's
own identifiers (Google volume id; Open Library edition and work keys) kept for provenance. A record is used
only if it passes verify() here, which the builder and the importer both apply:

* the source itself states the edition's language, and it is one of BookWorm's Indian languages;
* text in that language's own script corroborates it: the title, subtitle, description or an author's name
  (many real editions carry a transliterated title; one whose metadata is all Latin can't be checked, so it
  is left out);
* at least one author is named, and it names someone: books from a machine-generation imprint, or with a
  generic placeholder for a byline (e.g. "ಕನ್ನಡ ಬರಹಗಾರ", "Kannada writer"), are left out;
* it has a stable identity: an ISBN-13 with a valid checksum, or the source's own Google Books volume id.
  That identity is also what makes a second import change nothing.

`is_translation` is recorded only where the source makes it clear (Open Library: the work's own title is in
another script); otherwise it is left unknown rather than guessed."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.languages import INDIAN_LANGUAGES, SCRIPT_LANGUAGES, dominant_script
from app.core.text import is_valid_isbn13
from app.integrations.metadata import BookMetadata
from app.models.book import Book, BookEdition
from app.services.catalogue import find_book_by_isbn, upsert_book

logger = logging.getLogger("bookworm.catalogue.indian")

DATA_FILE = Path(__file__).with_name("indian_catalogue.json")
MAX_TITLE = 300
MAX_DESCRIPTION = 3000

# Seen in the sources, and not a person: a machine-generated series ("సూపరు మేధ", "super intelligence", from the
# imprint AIPub) and a placeholder byline ("ಕನ್ನಡ ಬರಹಗಾರ", "Kannada writer"). Extend as more are found.
PLACEHOLDER_AUTHORS = frozenset({"సూపరు మేధ", "ಕನ್ನಡ ಬರಹಗಾರ", "kannada barahagaara"})
MACHINE_IMPRINTS = frozenset({"aipub"})


def native_script(code: str) -> str | None:
    """The script a language's own titles are written in (e.g. "hi" -> "DEVANAGARI")."""
    for script, langs in SCRIPT_LANGUAGES.items():
        if code in langs and script != "LATIN":
            return script
    return None


def verify(rec: dict) -> str | None:
    """Why the record can't be used, or None when it meets every rule."""
    lang = rec.get("language")
    if lang not in INDIAN_LANGUAGES:
        return f"language {lang!r} is not one of the Indian languages"
    title = (rec.get("title") or "").strip()
    if not title or len(title) > MAX_TITLE:
        return "missing or overlong title"
    authors = [a for a in rec.get("authors") or [] if isinstance(a, str) and a.strip()]
    if not authors:
        return "no author"
    if any(a.strip().lower() in PLACEHOLDER_AUTHORS for a in authors) \
            or (rec.get("publisher") or "").strip().lower() in MACHINE_IMPRINTS:
        return "no author named (machine-generated or placeholder byline)"
    if not has_native_evidence(rec):
        return f"nothing written in the {lang} script"
    if not rec.get("sources"):
        return "no source recorded"
    isbn = rec.get("isbn13")
    if isbn is not None and not is_valid_isbn13(str(isbn)):
        return "invalid ISBN-13"
    if not isbn and not google_volume_id(rec):
        return "no ISBN or source id"
    return None


def has_native_evidence(rec: dict) -> bool:
    script = native_script(rec.get("language") or "")
    if script is None:
        return False
    texts = [rec.get("title") or "", rec.get("subtitle") or "", (rec.get("description") or "")[:600],
             *[a for a in rec.get("authors") or [] if isinstance(a, str)]]
    return any(dominant_script(t) == script for t in texts if t)


def google_volume_id(rec: dict) -> str | None:
    return next((s.get("id") for s in rec.get("sources") or [] if s.get("provider") == "google_books" and s.get("id")), None)


def _source_ids(rec: dict) -> tuple[str | None, str | None]:
    """(Google volume id, Open Library work key for an original-language work)."""
    google = google_volume_id(rec)
    work = next((s.get("work_key") for s in rec["sources"] if s.get("provider") == "open_library"
                 and s.get("work_key") and s.get("original_language_work") is True), None)
    return google, work


def import_indian_catalogue(db: Session, path: Path = DATA_FILE) -> dict:
    """Add (or enrich) the verified editions. Safe to run again: known ISBNs are matched, not duplicated."""
    data = json.loads(path.read_text(encoding="utf-8"))
    created = existing = skipped = 0
    by_language: dict[str, int] = {}
    for rec in data.get("books", []):
        problem = verify(rec)
        if problem:
            skipped += 1
            logger.info("skipped catalogue record", extra={"data": {"isbn13": rec.get("isbn13"), "reason": problem}})
            continue
        isbn = rec.get("isbn13")
        google_id, work_key = _source_ids(rec)
        found = find_book_by_isbn(db, isbn) if isbn else None
        if found is None and google_id:
            found = db.scalar(select(Book).where(Book.google_volume_id == google_id))
        meta = BookMetadata(
            title=rec["title"].strip(), source="google_books" if google_id else "open_library", source_id=google_id,
            subtitle=rec.get("subtitle"), authors=[a.strip() for a in rec["authors"] if a.strip()][:6],
            description=(rec.get("description") or None) and rec["description"][:MAX_DESCRIPTION],
            language=rec["language"], published_year=rec.get("published_year"), page_count=rec.get("page_count"),
            publisher=rec.get("publisher"), isbns=[isbn] if isbn else [], cover_url=rec.get("cover_url"),
            subjects=[c for c in rec.get("categories") or [] if isinstance(c, str)][:5],
            work_key=work_key,
        )
        book = upsert_book(db, meta)
        if found is None:
            book.source = meta.source
            created += 1
        else:
            existing += 1
        edition = db.scalar(select(BookEdition).where(BookEdition.isbn13 == isbn)) if isbn else None
        if edition is not None and rec.get("is_translation") is not None:
            edition.is_translation = bool(rec["is_translation"])
        by_language[rec["language"]] = by_language.get(rec["language"], 0) + 1
    db.commit()
    return {"created": created, "already_present": existing, "skipped": skipped, "by_language": by_language,
            "total_indian_language_books": sum(
                1 for _ in db.scalars(select(Book.id).where(Book.language.in_(sorted(INDIAN_LANGUAGES)))))}
