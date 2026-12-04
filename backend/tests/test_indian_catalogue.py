"""Indian-language editions: only verifiable records are imported, idempotently, without disturbing other books.

The records below are test fixtures shaped like the committed catalogue file; they never reach the app's data."""

import json

import pytest
from sqlalchemy import select

from app.db.indian_catalogue import DATA_FILE, import_indian_catalogue, verify
from app.integrations.metadata import BookMetadata
from app.models.book import Book
from app.services.catalogue import find_book_by_isbn, upsert_book


def record(**over):
    rec = {
        "title": "गोदान", "subtitle": None, "authors": ["Premchand"], "language": "hi", "isbn13": "9788171783748",
        "publisher": "Test", "published_year": 1936, "page_count": 300, "description": None, "categories": ["Fiction"],
        "cover_url": None, "is_translation": False,
        "sources": [{"provider": "open_library", "edition_key": "/books/OL1M", "work_key": "/works/OLTEST1W",
                     "original_language_work": True}],
    }
    rec.update(over)
    return rec


def google(volume_id):
    return [{"provider": "google_books", "id": volume_id, "url": f"https://books.google.com/books?id={volume_id}"}]


@pytest.mark.parametrize("rec", [
    record(),
    record(title="Godaan", description="प्रेमचंद का प्रसिद्ध उपन्यास", isbn13=None, sources=google("vol-ok-1")),
    record(title="Pather Panchali", language="bn", authors=["বিভূতিভূষণ বন্দ্যোপাধ্যায়"], isbn13=None, sources=google("vol-ok-2")),
    record(title="سرمایہ", language="ur", isbn13="9780306406157"),
])
def test_verifiable_records_pass(rec):
    assert verify(rec) is None


@pytest.mark.parametrize("rec,why", [
    (record(title="Godaan", description="A famous novel."), "script"),          # nothing in Devanagari
    (record(title="கோதான்", description=None), "script"),                        # Tamil text tagged Hindi
    (record(language="en"), "Indian"),
    (record(language="xx"), "Indian"),
    (record(authors=[]), "author"),
    (record(authors=["  "]), "author"),
    (record(isbn13="9788171783749"), "ISBN"),                                    # bad checksum
    (record(isbn13=None), "ISBN or source id"),                                  # no identity at all
    (record(sources=[]), "source"),
    (record(title=""), "title"),
    (record(title="తెనాలి రామకృష్ణ కథలు", language="te", authors=["సూపరు మేధ"]), "machine-generated"),
    (record(title="తెనాలి కథలు", language="te", authors=["Someone"], publisher="AIPub"), "machine-generated"),
    (record(title="ಕಂದನ ನೀತಿ ಕಥೆಗಳು", language="kn", authors=["ಕನ್ನಡ ಬರಹಗಾರ"]), "placeholder"),
])
def test_unverifiable_records_are_rejected(rec, why):
    problem = verify(rec)
    assert problem and why.lower() in problem.lower()


@pytest.mark.parametrize("title,authors,lang,proper", [
    ("গল্পের খোঁজে ও অন্যান্য - অলকা সারাওগী - ভাষা সংসদ / GOLPER", ["অলকা সারাওগী"], "bn", "গল্পের খোঁজে ও অন্যান্য"),
    ("Sadho - Gujarati eBook", ["Ashokpuri Goswami"], "gu", "Sadho"),
    ("Mahadevi | Bengali Historical Novel | Paperback", ["A. Writer"], "bn", "Mahadevi"),
    ("Radio natikalu - Volume 2", ["గొల్లపూడి మారుతీరావు"], "te", "Radio natikalu - Volume 2"),
    ("Abhivykti - emotions and thoughts", ["Abhigna Maisuria"], "gu", "Abhivykti - emotions and thoughts"),
])
def test_only_marketing_tails_are_cut_from_titles(title, authors, lang, proper):
    from app.db.build_indian_catalogue import tidy_title

    rec = tidy_title({"title": title, "source_title": None, "authors": authors, "language": lang})
    assert rec["title"] == proper
    assert rec["source_title"] == (title if proper != title else None)
    assert tidy_title(dict(rec)) == rec, "tidying twice changes nothing"


@pytest.fixture
def catalogue_file(tmp_path):
    def write(books):
        path = tmp_path / "indian.json"
        path.write_text(json.dumps({"books": books}, ensure_ascii=False), encoding="utf-8")
        return path
    return write


TEST_ISBNS = ("9788171783748", "9788186775608", "9780306406157")


@pytest.fixture
def cleanup(db):
    yield
    books = [find_book_by_isbn(db, isbn) for isbn in TEST_ISBNS]
    books += list(db.scalars(select(Book).where(Book.google_volume_id == "vol-test-pather")))
    books += list(db.scalars(select(Book).where(Book.title == "Harry Potter Original Test")))
    for b in {b.id: b for b in books if b is not None}.values():
        db.delete(b)  # editions go with the book (ORM cascade)
    db.commit()


def test_import_is_idempotent_and_keeps_source_ids(db, catalogue_file, cleanup, client):
    translation = record(
        title="हैरी पॉटर और पारस पत्थर", authors=["J. K. Rowling"], isbn13="9788186775608", is_translation=True,
        sources=[{"provider": "open_library", "edition_key": "/books/OL2M", "work_key": "/works/OLTESTHP",
                  "original_language_work": False}])
    bengali = record(title="পথের পাঁচালী", language="bn", authors=["Bibhutibhushan Bandyopadhyay"], isbn13=None,
                     sources=google("vol-test-pather"), is_translation=None)
    junk = record(title="Latin Only", description="no native text", isbn13="9780306406157")
    path = catalogue_file([record(), translation, bengali, junk])

    # An English original already holds the translation's work key: it must stay untouched.
    original = upsert_book(db, BookMetadata(title="Harry Potter Original Test", source="open_library",
                                            authors=["J. K. Rowling"], language="en", work_key="/works/OLTESTHP"))
    db.commit()

    first = import_indian_catalogue(db, path)
    assert first["created"] == 3 and first["skipped"] == 1 and first["by_language"] == {"hi": 2, "bn": 1}
    again = import_indian_catalogue(db, path)
    assert again["created"] == 0 and again["already_present"] == 3

    godaan = find_book_by_isbn(db, "9788171783748")
    assert godaan.language == "hi" and godaan.openlibrary_work_key == "/works/OLTEST1W"
    assert [e.isbn13 for e in godaan.editions] == ["9788171783748"] and godaan.editions[0].is_translation is False

    hp = find_book_by_isbn(db, "9788186775608")
    assert hp.id != original.id and hp.openlibrary_work_key is None and hp.editions[0].is_translation is True
    db.refresh(original)
    assert original.language == "en" and original.title == "Harry Potter Original Test"

    pather = db.scalar(select(Book).where(Book.google_volume_id == "vol-test-pather"))
    assert pather.google_volume_id == "vol-test-pather" and pather.language == "bn" and pather.source == "google_books"

    # Language filters and author search find them.
    hindi = client.get("/api/books", params={"language": "hi", "page_size": 60}).json()
    assert {"गोदान", "हैरी पॉटर और पारस पत्थर"} <= {b["title"] for b in hindi["items"]}
    by_author = client.get("/api/books", params={"author": "Bandyopadhyay"}).json()
    assert "পথের পাঁচালী" in {b["title"] for b in by_author["items"]}
    native = client.get("/api/books", params={"q": "गोदान"}).json()
    assert godaan.id in {b["id"] for b in native["items"]}
    assert native["items"][0]["title"] == "गोदान"


def test_the_committed_catalogue_file_only_holds_verified_records():
    if not DATA_FILE.exists():
        pytest.skip("catalogue file not built")
    data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    books = data["books"]
    assert books, "the committed catalogue should not be empty"
    problems = [(b.get("title"), verify(b)) for b in books if verify(b)]
    assert problems == []
    idents = [b.get("isbn13") or next(s["id"] for s in b["sources"] if s.get("provider") == "google_books") for b in books]
    assert len(idents) == len(set(idents)), "no edition appears twice"
    for b in books:
        assert all(s.get("provider") in ("google_books", "open_library") for s in b["sources"])
        assert b.get("fetched_at"), "every record says when it was fetched"
        if b.get("source_title"):
            assert b["source_title"].startswith(b["title"]), "a tidied title is the start of the source's own"
