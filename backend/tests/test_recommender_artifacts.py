"""Recommender: one slot per work, implicit affinity, and the stored content model."""

import io

import numpy as np
import pytest
from sqlalchemy import delete, func, select

from app.models.artifacts import ModelArtifact
from app.recommender import content as content_mod
from app.recommender.content import (
    ARTIFACT_NAME,
    deserialize_model,
    fit_content_model,
    get_content_model,
    serialize_model,
)
from app.recommender.hybrid import BookLite, HybridRecommender, RecConfig, work_key
from app.recommender.signals import aggregate
from tests.test_recommender import BOOKS, NOW, FakeBook, rating


def lites(books):
    return {b.id: BookLite(b.id, b.title, b.author_names, {g.name.lower() for g in b.genres}, b.language, b.page_count,
                           (None, None), b.description, work_key(b.title, b.author_names)) for b in books}


# ---------------------------------------------------------------- one slot per work


def test_work_key_matches_editions_not_different_books():
    assert work_key("The Hobbit", ["J. R. R. Tolkien"]) == work_key("Hobbit: or There and Back Again", ["J.R.R. Tolkien"])
    assert work_key("Dune", ["Frank Herbert"]) != work_key("Dune Messiah", ["Frank Herbert"])
    assert work_key("Emma", ["Jane Austen"]) != work_key("Emma", ["Someone Else"])
    assert work_key("गोदान", ["प्रेमचंद"]) == work_key("गोदान", ["मुंशी प्रेमचंद"])
    assert work_key("", []) == ""


def test_a_second_edition_is_never_recommended_alongside_the_first():
    books = BOOKS + [FakeBook(9, "Python Basics: Second Edition", "A. Coder", ["Programming", "Python"],
                              "learn python programming for beginners, revised", 260)]
    content = fit_content_model(books)
    rec = HybridRecommender(content, aggregate([rating(1, 3, 5)], 60, NOW), lites(books), RecConfig(max_per_author=5))
    ids = [i.book_id for i in rec.recommend(1, k=8).items]
    assert len({1, 9} & set(ids)) == 1


def test_another_edition_of_an_owned_book_is_excluded():
    books = BOOKS + [FakeBook(9, "Python Basics", "A. Coder", ["Programming"], "python for beginners (paperback)", 250)]
    content = fit_content_model(books)
    rec = HybridRecommender(content, aggregate([], 60, NOW), lites(books), RecConfig())
    ids = [i.book_id for i in rec.recommend(1, k=8, exclude={1}).items]
    assert 1 not in ids and 9 not in ids


# ---------------------------------------------------------------- implicit affinity


def test_authors_the_reader_enjoyed_are_boosted_and_explained():
    books = BOOKS + [FakeBook(10, "Cold Harbour", "T. Hriller", ["Thriller"], "a quiet harbour town", 300)]
    content = fit_content_model(books)
    events = [rating(1, 4, 5), rating(1, 5, 5)]
    rec = HybridRecommender(content, aggregate(events, 60, NOW), lites(books), RecConfig(max_per_author=3))
    liked_authors, _ = rec.implicit_affinity(rec.signals.user_items(1))
    assert liked_authors == {"t. hriller"}
    items = rec.recommend(1, k=3).items
    assert items[0].book_id == 10, "the unread book by the author the reader rated highly comes first"
    assert any("T. Hriller, whose books you've enjoyed" in r.text for r in items[0].reasons)


def test_language_affinity_only_for_languages_other_than_the_catalogues_main_one():
    books = BOOKS + [FakeBook(11, "Kahani", "R. Lekhak", ["Fiction"], "kahani gaon", 200, lang="hi"),
                     FakeBook(12, "Doosri Kahani", "S. Lekhak", ["Fiction"], "shahar ki kahani", 220, lang="hi")]
    content = fit_content_model(books)
    rec = HybridRecommender(content, aggregate([rating(1, 11, 5)], 60, NOW), lites(books), RecConfig())
    assert rec.implicit_affinity(rec.signals.user_items(1))[1] == {"hi"}
    english_reader = HybridRecommender(content, aggregate([rating(2, 1, 5)], 60, NOW), lites(books), RecConfig())
    assert english_reader.implicit_affinity(english_reader.signals.user_items(2))[1] == set()
    assert rec.recommend(1, k=2).items[0].book_id == 12


# ---------------------------------------------------------------- stored model


def test_model_round_trips_through_plain_arrays():
    model = fit_content_model(BOOKS)
    again = deserialize_model(serialize_model(model))
    assert again.book_ids == model.book_ids
    assert np.allclose(again.matrix, model.matrix)
    assert np.allclose(again.encode_text("python programming"), model.encode_text("python programming"))


def test_damaged_or_pickled_artifacts_are_rejected():
    blob = serialize_model(fit_content_model(BOOKS))
    with pytest.raises(Exception):
        deserialize_model(blob[: len(blob) // 2])
    with pytest.raises(Exception):
        deserialize_model(b"not a model")
    buf = io.BytesIO()
    np.savez(buf, book_ids=np.array([object()], dtype=object))
    with pytest.raises(ValueError):  # object arrays need pickle, which is never allowed
        deserialize_model(buf.getvalue())
    bad = io.BytesIO()
    np.savez(bad, book_ids=np.array([1, 2]), idf=np.array([1.0]), data=np.array([1.0], dtype=np.float32),
             indices=np.array([5], dtype=np.int32), indptr=np.array([0, 1, 1]), shape=np.array([2, 1]),
             terms=np.frombuffer(b'["a"]', dtype=np.uint8))
    with pytest.raises(ValueError):  # a column index outside the matrix
        deserialize_model(bad.getvalue())


@pytest.fixture
def fresh_store(db):
    db.execute(delete(ModelArtifact))
    db.commit()
    content_mod.reset_cache()
    yield
    content_mod.reset_cache()


def count_fits(monkeypatch):
    calls = []
    real = content_mod.fit_content_model

    def counting(books):
        calls.append(len(books))
        return real(books)

    monkeypatch.setattr(content_mod, "fit_content_model", counting)
    return calls


def test_a_new_instance_loads_the_stored_model_instead_of_training(db, fresh_store, monkeypatch):
    fits = count_fits(monkeypatch)
    first = get_content_model(db)
    assert fits and content_mod.loaded_state()["source"] == "trained"
    assert db.scalar(select(func.count(ModelArtifact.id)).where(ModelArtifact.name == ARTIFACT_NAME)) == 1
    content_mod.reset_cache()  # what a fresh server instance starts with
    fits.clear()
    second = get_content_model(db)
    assert fits == [] and content_mod.loaded_state()["source"] == "loaded"
    assert second.book_ids == first.book_ids and np.allclose(second.matrix, first.matrix)


def test_a_corrupted_stored_model_is_replaced_by_a_fresh_one(db, fresh_store, monkeypatch):
    get_content_model(db)
    row = db.scalar(select(ModelArtifact).where(ModelArtifact.name == ARTIFACT_NAME))
    row.payload = row.payload[:100]
    db.commit()
    content_mod.reset_cache()
    fits = count_fits(monkeypatch)
    model = get_content_model(db)
    assert fits and model.book_ids and content_mod.loaded_state()["source"] == "trained"
    db.expire_all()
    rows = list(db.scalars(select(ModelArtifact).where(ModelArtifact.name == ARTIFACT_NAME)))
    assert len(rows) == 1 and len(rows[0].payload) > 100


def test_a_catalogue_change_trains_a_new_model(db, fresh_store):
    from app.integrations.metadata import BookMetadata
    from app.services.catalogue import upsert_book

    before = get_content_model(db)
    upsert_book(db, BookMetadata(title="A Freshly Added Book", source="google_books", source_id="artifact-test-new",
                                 authors=["New Author"], description="brand new"))
    db.commit()
    after = get_content_model(db)
    assert len(after.book_ids) == len(before.book_ids) + 1
    assert db.scalar(select(func.count(ModelArtifact.id)).where(ModelArtifact.name == ARTIFACT_NAME)) == 2


def test_old_artifacts_are_pruned(db, fresh_store, monkeypatch):
    monkeypatch.setattr(content_mod, "KEEP_ARTIFACTS", 1)
    get_content_model(db)
    monkeypatch.setattr(content_mod, "DOCUMENT_VERSION", 999)  # as if book_document changed
    content_mod.reset_cache()
    get_content_model(db)
    assert db.scalar(select(func.count(ModelArtifact.id)).where(ModelArtifact.name == ARTIFACT_NAME)) == 1


def test_the_store_failing_still_gives_a_working_model(db, fresh_store, monkeypatch):
    from sqlalchemy.exc import OperationalError

    def broken(*a, **k):
        raise OperationalError("SELECT", {}, Exception("store down"))

    monkeypatch.setattr(content_mod, "_load_artifact", broken)
    model = get_content_model(db)
    assert model.book_ids and content_mod.loaded_state()["source"] == "trained-in-memory"


def test_health_never_trains(client, fresh_store, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("health must not train")

    monkeypatch.setattr(content_mod, "fit_content_model", boom)
    monkeypatch.setattr(content_mod, "_load_or_train", boom)
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json()["content_model"] == "not loaded yet"
