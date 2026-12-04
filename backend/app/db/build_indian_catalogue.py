"""Build indian_catalogue.json: verified Indian-language editions from Google Books and Open Library.

Run with internet access (uses GOOGLE_BOOKS_API_KEY when set):
    python -m app.db.build_indian_catalogue [--scale 1.0]

The output is committed and imported with `python -m app.cli import-indian-catalogue`. Every record is an
edition exactly as a source describes it; the rules each one must pass are in indian_catalogue.verify().
The search terms below are only queries (common words for "novel", "stories", "poetry", "history" and the
like in each language); they decide what is looked at, never what is stored.

The only change made to source text: a marketing tail in a title is dropped, keeping the title proper, and the
source's full title is kept in `source_title`. A tail is what follows " | " ("Mahadevi | Bengali Historical
Novel | ..."), or a " - " part that repeats the author, names the language or says "eBook" ("Sadho - Gujarati
eBook", "গল্পের খোঁজে ও অন্যান্য - অলকা সারাওগী - ভাষা সংসদ").

`--refine` re-applies the current rules and title tidying to the committed file without fetching anything.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone

import httpx

from app.core.config import get_settings
from app.core.languages import LANGUAGE_NAMES, dominant_script
from app.core.text import normalize_name, normalize_title, to_isbn13
from app.db.indian_catalogue import DATA_FILE, google_volume_id, native_script, verify
from app.integrations.http import USER_AGENT
from app.integrations.metadata import _LANG_3_TO_2

GB_URL = "https://www.googleapis.com/books/v1/volumes"
OL_URL = "https://openlibrary.org/search.json"
GB_FIELDS = ("totalItems,items(id,volumeInfo(title,subtitle,authors,publisher,publishedDate,description,"
             "industryIdentifiers,pageCount,categories,imageLinks/thumbnail,language,printType))")
OL_FIELDS = ("key,title,author_name,subject,editions,editions.key,editions.title,editions.language,editions.isbn,"
             "editions.publisher,editions.publish_date,editions.cover_i")

# language -> (Open Library code, how many editions to keep, search terms)
LANGUAGES: dict[str, tuple[str, int, list[str]]] = {
    "hi": ("hin", 60, ["उपन्यास", "कहानियाँ", "कविता", "इतिहास", "जीवनी"]),
    "bn": ("ben", 60, ["উপন্যাস", "গল্প", "কবিতা", "ইতিহাস", "রচনাবলী"]),
    "ta": ("tam", 40, ["நாவல்", "கதைகள்", "கவிதை", "வரலாறு"]),
    "te": ("tel", 40, ["నవల", "కథలు", "కవిత్వం", "చరిత్ర"]),
    "mr": ("mar", 40, ["कादंबरी", "कथा", "कविता", "इतिहास"]),
    "gu": ("guj", 40, ["નવલકથા", "વાર્તા", "કવિતા", "ઇતિહાસ"]),
    "kn": ("kan", 40, ["ಕಾದಂಬರಿ", "ಕಥೆಗಳು", "ಕವಿತೆ", "ಇತಿಹಾಸ"]),
    "ml": ("mal", 40, ["നോവൽ", "കഥകൾ", "കവിത", "ചരിത്രം"]),
    "ur": ("urd", 40, ["ناول", "افسانے", "شاعری", "تاریخ"]),
    "pa": ("pan", 25, ["ਨਾਵਲ", "ਕਹਾਣੀਆਂ", "ਕਵਿਤਾ", "ਇਤਿਹਾਸ"]),
    "or": ("ori", 25, ["ଉପନ୍ୟାସ", "ଗଳ୍ପ", "କବିତା", "ଇତିହାସ"]),
    "as": ("asm", 25, ["উপন্যাস", "গল্প", "কবিতা", "ইতিহাস"]),
    "sa": ("san", 20, ["काव्य", "नाटक", "स्तोत्र", "संस्कृत"]),
}
GB_PAGE_SIZE = 20  # Google returns at most 20 per page for these queries
GB_PAGES = 3
OL_PAGES = 5  # 100 results each
PAUSE_SECONDS = 1.0  # stay well inside both services' fair-use limits


def _year(text) -> int | None:
    digits = "".join(ch for ch in str(text or "")[:4] if ch.isdigit())
    year = int(digits) if len(digits) == 4 else None
    return year if year and 1500 <= year <= datetime.now(timezone.utc).year else None


def _isbn13(identifiers: list[str]) -> str | None:
    for raw in identifiers:
        isbn = to_isbn13(raw)
        if isbn:
            return isbn
    return None


def _title_proper(title: str, authors: list[str] = (), lang: str = "") -> str:
    title = title.split(" | ")[0].strip()
    parts = title.split(" - ")
    names = {normalize_name(a) for a in authors if a.strip()}
    language = LANGUAGE_NAMES.get(lang, "").lower()
    for i, part in enumerate(parts[1:], start=1):
        low = part.strip().lower()
        if normalize_name(part) in names or "ebook" in low or (language and low.startswith(language)):
            return " - ".join(parts[:i]).strip()
    return title


def tidy_title(rec: dict) -> dict:
    """Set the title proper from the source's full title, keeping that in `source_title` when they differ."""
    full = rec.get("source_title") or rec["title"]
    proper = _title_proper(full, rec.get("authors") or [], rec.get("language") or "")
    rec["title"], rec["source_title"] = proper, (full if proper != full else None)
    return rec


def from_google(item: dict, lang: str, query: str, now: str) -> dict | None:
    v = item.get("volumeInfo") or {}
    if v.get("language") != lang or v.get("printType") not in (None, "BOOK") or not item.get("id"):
        return None
    ids = [i.get("identifier", "") for i in v.get("industryIdentifiers") or [] if i.get("type") in ("ISBN_13", "ISBN_10")]
    thumb = (v.get("imageLinks") or {}).get("thumbnail")
    return tidy_title({
        "title": (v.get("title") or "").strip(), "source_title": None,
        "subtitle": v.get("subtitle"), "authors": [a.strip() for a in v.get("authors") or [] if a.strip()],
        "language": lang, "isbn13": _isbn13(ids), "publisher": v.get("publisher"),
        "published_year": _year(v.get("publishedDate")), "page_count": v.get("pageCount") or None,
        "description": (v.get("description") or None) and v["description"][:3000], "categories": v.get("categories") or [],
        "cover_url": thumb.replace("http://", "https://") if thumb else None, "is_translation": None,
        "sources": [{"provider": "google_books", "id": item["id"], "url": f"https://books.google.com/books?id={item['id']}"}],
        "query": f"google_books q={query} langRestrict={lang}", "fetched_at": now,
    })


def from_open_library(doc: dict, lang: str, ol_code: str, now: str) -> dict | None:
    eds = (doc.get("editions") or {}).get("docs") or []
    if not eds:
        return None
    e = eds[0]
    if e.get("language") != [ol_code] or _LANG_3_TO_2.get(ol_code) != lang:
        return None
    work_title = doc.get("title") or ""
    original = dominant_script(work_title) == native_script(lang) if work_title else None
    isbn = _isbn13(e.get("isbn") or [])
    if not isbn:
        return None  # an Open Library edition is only importable by ISBN
    cover = f"https://covers.openlibrary.org/b/id/{e['cover_i']}-L.jpg" if e.get("cover_i") else None
    return tidy_title({
        "title": (e.get("title") or "").strip(), "source_title": None,
        "subtitle": None, "authors": doc.get("author_name") or [],
        "language": lang, "isbn13": isbn, "publisher": (e.get("publisher") or [None])[0],
        "published_year": _year((e.get("publish_date") or [None])[0]), "page_count": None, "description": None,
        "categories": [s for s in (doc.get("subject") or [])[:5] if isinstance(s, str) and len(s) <= 40],
        "cover_url": cover, "is_translation": (not original) if original is not None else None,
        "sources": [{"provider": "open_library", "edition_key": e.get("key"), "work_key": doc.get("key"),
                     "original_language_work": original, "url": f"https://openlibrary.org{e.get('key')}"}],
        "query": f"open_library q=language:{ol_code}", "fetched_at": now,
    })


def rank(rec: dict) -> tuple:
    """Prefer editions whose own title is in the language's script, then ones with an ISBN and a cover."""
    return (dominant_script(rec["title"]) == native_script(rec["language"]), bool(rec.get("isbn13")),
            bool(rec.get("cover_url")), rec.get("source_title") is None)


def merge(into: dict, other: dict) -> None:
    """The same edition found twice: one record carrying both sources' identifiers."""
    into["sources"].extend(s for s in other["sources"] if s not in into["sources"])
    for field in ("isbn13", "cover_url", "description", "publisher", "published_year", "page_count", "is_translation"):
        if into.get(field) in (None, "", []) and other.get(field) not in (None, "", []):
            into[field] = other[field]


def keep(candidates: list[dict], target: int | None = None) -> list[dict]:
    """The best-ranked edition of each work (title and first author), up to `target`."""
    kept: list[dict] = []
    works: set[tuple[str, str]] = set()
    for rec in sorted(candidates, key=rank, reverse=True):
        work = (normalize_title(rec["title"]), normalize_name(rec["authors"][0]))
        if work in works:
            continue  # one edition per work and language
        works.add(work)
        kept.append(rec)
        if target is not None and len(kept) >= target:
            break
    return kept


def refine(data: dict) -> dict:
    """Re-apply today's rules to an already-built file: tidy titles, drop records that no longer pass."""
    books, dropped = [], {}
    for lang in dict.fromkeys(b["language"] for b in data["books"]):
        passing = []
        for rec in (tidy_title(dict(b)) for b in data["books"] if b["language"] == lang):
            problem = verify(rec)
            if problem:
                dropped[problem] = dropped.get(problem, 0) + 1
            else:
                passing.append(rec)
        kept = keep(passing)
        books.extend(kept)
        data["report"].setdefault(lang, {})["kept"] = len(kept)
    print(f"refined: {len(books)} kept, dropped {dropped}", file=sys.stderr)
    return {**data, "books": books, "refined_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat()}


def _get(http: httpx.Client, url: str, params: dict) -> dict:
    r = http.get(url, params=params)
    r.raise_for_status()
    time.sleep(PAUSE_SECONDS)
    return r.json()


def build(scale: float = 1.0) -> dict:
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    key = get_settings().google_books_api_key
    books: list[dict] = []
    report: dict[str, dict] = {}
    with httpx.Client(timeout=30, headers={"User-Agent": USER_AGENT}) as http:
        for lang, (ol_code, target, terms) in LANGUAGES.items():
            target = max(1, round(target * scale))
            candidates: dict[str, dict] = {}  # identity -> record
            rejected: dict[str, int] = {}
            errors: list[str] = []

            def consider(rec: dict | None) -> None:
                if rec is None:
                    return
                problem = verify(rec)
                if problem:
                    rejected[problem] = rejected.get(problem, 0) + 1
                    return
                ident = rec.get("isbn13") or google_volume_id(rec)
                twin = candidates.get(ident) or next(
                    (c for c in candidates.values() if rec.get("isbn13") and c.get("isbn13") == rec["isbn13"]), None)
                if twin:
                    merge(twin, rec)
                else:
                    candidates[ident] = rec

            for term in terms:
                for page in range(GB_PAGES):
                    params = {"q": term, "langRestrict": lang, "printType": "books", "maxResults": GB_PAGE_SIZE,
                              "startIndex": page * GB_PAGE_SIZE, "fields": GB_FIELDS}
                    if key:
                        params["key"] = key
                    try:
                        data = _get(http, GB_URL, params)
                    except httpx.HTTPError as exc:
                        errors.append(f"google {term} p{page}: {type(exc).__name__}")
                        break
                    items = data.get("items") or []
                    for item in items:
                        consider(from_google(item, lang, term, now))
                    if len(items) < GB_PAGE_SIZE:
                        break
            for page in range(1, OL_PAGES + 1):
                try:
                    data = _get(http, OL_URL, {"q": f"language:{ol_code}", "fields": OL_FIELDS, "limit": 100, "page": page})
                except httpx.HTTPError as exc:
                    errors.append(f"open_library p{page}: {type(exc).__name__}")
                    break
                for doc in data.get("docs") or []:
                    consider(from_open_library(doc, lang, ol_code, now))

            kept = keep(list(candidates.values()), target)
            books.extend(kept)
            report[lang] = {"kept": len(kept), "target": target, "verified_candidates": len(candidates),
                            "rejected": rejected, "errors": errors}
            print(f"{lang}: kept {len(kept)}/{target} of {len(candidates)} verified  rejected={rejected}  errors={errors}",
                  file=sys.stderr)
    return {
        "generated_at": now,
        "description": "Real Indian-language editions from Google Books and Open Library. Each record keeps its "
                       "source identifiers; see app/db/indian_catalogue.py for the rules every record passed.",
        "report": report,
        "books": books,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--scale", type=float, default=1.0, help="multiply every language's target (e.g. 0.5)")
    parser.add_argument("--refine", action="store_true", help="re-apply the rules to the existing file; no fetching")
    args = parser.parse_args()
    out = refine(json.loads(DATA_FILE.read_text(encoding="utf-8"))) if args.refine else build(args.scale)
    DATA_FILE.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {len(out['books'])} editions to {DATA_FILE}", file=sys.stderr)


if __name__ == "__main__":
    main()
