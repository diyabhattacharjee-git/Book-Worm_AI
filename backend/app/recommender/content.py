"""Content representation of books: TF-IDF (default) or sentence embeddings.

The model is *fitted* on the current catalogue (TfidfVectorizer.fit_transform)
and cached until the catalogue changes. Sentence-transformer embeddings are used
only when EMBEDDINGS_BACKEND=sentence-transformers and the optional package and
model are available locally; otherwise TF-IDF is used and the status endpoint
reports which backend is active.

The fitted TF-IDF model is also stored in the database (model_artifacts), keyed by a signature of the
artifact format, the training settings and the catalogue. A fresh server instance loads it instead of
training again; a Postgres advisory lock makes concurrent instances train once and the rest wait and load.
Artifacts are plain numpy arrays and JSON, read with allow_pickle=False, and checked (checksum, shapes,
finite values) before use; anything unusable is discarded and the model is trained in memory instead.
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import re
import threading
from dataclasses import dataclass

import numpy as np
from scipy import sparse
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.preprocessing import normalize
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import OperationalError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.base import as_utc
from app.models.artifacts import ModelArtifact
from app.models.book import Book

logger = logging.getLogger("bookworm.recommender.content")

# Light query expansion so short natural-language queries hit catalogue vocabulary.
SYNONYMS = {
    "ml": "machine learning", "ai": "artificial intelligence machine learning", "dl": "deep learning",
    "coding": "programming software", "code": "programming software", "developer": "programming software",
    "finance": "personal finance money investing", "money": "personal finance money",
    "invest": "investing finance", "habits": "habit productivity self-help", "thriller": "thriller suspense mystery",
    "scary": "horror", "spooky": "horror", "romantic": "romance love", "space": "science fiction space astronaut",
    "scifi": "science fiction", "sci-fi": "science fiction", "motivational": "inspirational self-help",
    "inspiring": "inspirational", "startup": "entrepreneurship startup business", "data": "data science",
    "python": "python programming", "twist": "twist suspense psychological thriller",
    "mind": "psychology", "history": "history", "india": "indian", "indian": "indian",
}


# Bump when book_document() changes, so stored models trained on the old documents are not reused.
DOCUMENT_VERSION = 1


def book_document(book: Book) -> str:
    subjects = [g.name for g in book.genres if g.kind != "genre"]
    curated = [g.name for g in book.genres if g.kind == "genre"]
    parts = [
        book.title, book.subtitle or "",
        " ".join(book.author_names),
        " ".join(subjects),
        # Curated genre tags are repeated so they carry more weight than long descriptions.
        " ".join(curated * 3),
        (book.description or "")[:2500],
    ]
    return " \n".join(p for p in parts if p)


def expand_query(text: str) -> str:
    words = re.findall(r"[a-z0-9\-]+", text.lower())
    extra = [SYNONYMS[w] for w in words if w in SYNONYMS]
    return text + " " + " ".join(extra)


@dataclass
class ContentModel:
    book_ids: list[int]
    index: dict[int, int]
    matrix: np.ndarray  # L2-normalised rows
    backend: str
    vectorizer: TfidfVectorizer | None = None
    encoder: object | None = None

    def vector(self, book_id: int) -> np.ndarray | None:
        i = self.index.get(book_id)
        return None if i is None else self.matrix[i]

    def encode_text(self, text: str) -> np.ndarray:
        if self.backend == "sentence-transformers" and self.encoder is not None:
            v = self.encoder.encode([text], normalize_embeddings=True)[0]  # type: ignore[attr-defined]
            return np.asarray(v, dtype=np.float32)
        v = self.vectorizer.transform([expand_query(text)]).toarray()[0]  # type: ignore[union-attr]
        n = np.linalg.norm(v)
        return v / n if n else v

    def similarities(self, vec: np.ndarray) -> np.ndarray:
        return self.matrix @ vec

    def item_similarity(self, a: int, b: int) -> float:
        va, vb = self.vector(a), self.vector(b)
        if va is None or vb is None:
            return 0.0
        return float(va @ vb)


def _try_sentence_transformer(docs: list[str]):
    try:
        from sentence_transformers import SentenceTransformer  # type: ignore
    except ImportError:
        logger.info("sentence-transformers not installed; using TF-IDF")
        return None, None
    try:
        model = SentenceTransformer(get_settings().embeddings_model)
        emb = model.encode(docs, normalize_embeddings=True, batch_size=32, show_progress_bar=False)
        return model, np.asarray(emb, dtype=np.float32)
    except Exception:  # model download/load failures fall back to TF-IDF
        logger.warning("could not load sentence-transformer model; using TF-IDF", exc_info=True)
        return None, None


# Word characters plus Indic vowel signs and viramas (U+0900-U+0D7F, without the danda punctuation), which
# Python's \w doesn't match: the default pattern would cut Hindi words into meaningless single letters.
_INDIC = chr(0x0900) + "-" + chr(0x0963) + chr(0x0966) + "-" + chr(0x0D7F)
TOKEN_PATTERN = r"(?u)[\w" + _INDIC + "]{2,}"
VECTORIZER_PARAMS = dict(stop_words="english", ngram_range=(1, 2), min_df=1, max_df=0.6, sublinear_tf=True,
                         max_features=40000, token_pattern=TOKEN_PATTERN)


def make_vectorizer() -> TfidfVectorizer:
    return TfidfVectorizer(**VECTORIZER_PARAMS)


def fit_content_model(books: list[Book]) -> ContentModel:
    docs = [book_document(b) for b in books]
    ids = [b.id for b in books]
    index = {bid: i for i, bid in enumerate(ids)}
    if get_settings().embeddings_backend == "sentence-transformers" and docs:
        encoder, emb = _try_sentence_transformer(docs)
        if encoder is not None:
            return ContentModel(ids, index, emb, "sentence-transformers", encoder=encoder)
    vec = make_vectorizer()
    if not docs:
        return ContentModel([], {}, np.zeros((0, 1), dtype=np.float32), "tfidf", vectorizer=vec.fit(["empty"]))
    m = vec.fit_transform(docs)
    m = normalize(m).toarray().astype(np.float32)
    return ContentModel(ids, index, m, "tfidf", vectorizer=vec)


# ------------------------------------------------------------------ stored artifacts
ARTIFACT_NAME = "content-tfidf"
ARTIFACT_FORMAT = 1  # bump when the stored layout changes
KEEP_ARTIFACTS = 3
TRAINING_LOCK_KEY = 0x426F6F6B  # pg_advisory_xact_lock key shared by every instance
TRAINING_LOCK_WAIT = "10s"


def artifact_signature(book_count: int, last_update) -> str:
    params = json.dumps(VECTORIZER_PARAMS, sort_keys=True, default=str)
    stamp = as_utc(last_update).isoformat() if last_update else "none"
    raw = f"{ARTIFACT_FORMAT}|{DOCUMENT_VERSION}|{params}|{book_count}|{stamp}"
    return hashlib.sha256(raw.encode()).hexdigest()


def serialize_model(model: ContentModel) -> bytes:
    """The TF-IDF model as a compressed .npz of plain arrays (no pickled objects)."""
    vec = model.vectorizer
    if model.backend != "tfidf" or vec is None:
        raise ValueError("only TF-IDF models are stored")
    terms = [t for t, _ in sorted(vec.vocabulary_.items(), key=lambda kv: kv[1])]
    m = sparse.csr_matrix(model.matrix)
    buf = io.BytesIO()
    np.savez_compressed(
        buf, book_ids=np.asarray(model.book_ids, dtype=np.int64), idf=np.asarray(vec.idf_, dtype=np.float64),
        data=m.data.astype(np.float32), indices=m.indices.astype(np.int32), indptr=m.indptr.astype(np.int64),
        shape=np.asarray(m.shape, dtype=np.int64),
        terms=np.frombuffer(json.dumps(terms, ensure_ascii=False).encode("utf-8"), dtype=np.uint8),
    )
    return buf.getvalue()


def deserialize_model(blob: bytes) -> ContentModel:
    """Rebuild a model from serialize_model() output. Raises ValueError (or a numpy error) if it is damaged."""
    with np.load(io.BytesIO(blob), allow_pickle=False) as z:
        ids = [int(i) for i in z["book_ids"]]
        idf = np.asarray(z["idf"], dtype=np.float64)
        terms = json.loads(z["terms"].tobytes().decode("utf-8"))
        shape = tuple(int(x) for x in z["shape"])
        m = sparse.csr_matrix((z["data"], z["indices"], z["indptr"]), shape=shape)
    m.check_format(full_check=True)
    if (len(shape) != 2 or len(ids) != shape[0] or len(set(ids)) != len(ids) or not isinstance(terms, list)
            or len(terms) != shape[1] or len(idf) != shape[1] or len(set(terms)) != len(terms)
            or not np.all(np.isfinite(idf)) or not np.all(np.isfinite(m.data))):
        raise ValueError("inconsistent model artifact")
    vec = make_vectorizer()
    vec.vocabulary_ = {str(t): i for i, t in enumerate(terms)}
    vec.idf_ = idf
    return ContentModel(ids, {b: i for i, b in enumerate(ids)}, m.toarray().astype(np.float32), "tfidf", vectorizer=vec)


def _load_artifact(s: Session, signature: str) -> ContentModel | None:
    row = s.scalar(select(ModelArtifact).where(ModelArtifact.name == ARTIFACT_NAME, ModelArtifact.signature == signature))
    if row is None:
        return None
    try:
        if row.format_version != ARTIFACT_FORMAT or hashlib.sha256(row.payload).hexdigest() != row.checksum:
            raise ValueError("artifact checksum or format mismatch")
        return deserialize_model(row.payload)
    except Exception:
        logger.warning("stored content model is unusable; it will be replaced", exc_info=True,
                       extra={"data": {"artifact_id": row.id}})
        s.delete(row)
        s.flush()
        return None


def _save_artifact(s: Session, signature: str, model: ContentModel) -> None:
    blob = serialize_model(model)
    s.add(ModelArtifact(name=ARTIFACT_NAME, signature=signature, format_version=ARTIFACT_FORMAT,
                        checksum=hashlib.sha256(blob).hexdigest(), size_bytes=len(blob), payload=blob,
                        meta={"books": len(model.book_ids), "features": int(model.matrix.shape[1]), "backend": model.backend}))
    s.flush()
    keep = select(ModelArtifact.id).where(ModelArtifact.name == ARTIFACT_NAME).order_by(
        ModelArtifact.created_at.desc(), ModelArtifact.id.desc()).limit(KEEP_ARTIFACTS).scalar_subquery()
    s.execute(delete(ModelArtifact).where(ModelArtifact.name == ARTIFACT_NAME, ModelArtifact.id.not_in(keep)))


def _training_lock(s: Session) -> bool:
    """Take the cross-instance training lock for this transaction (Postgres); True elsewhere."""
    if s.get_bind().dialect.name != "postgresql":
        return True
    try:
        s.execute(text(f"SET LOCAL lock_timeout = '{TRAINING_LOCK_WAIT}'"))
        s.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": TRAINING_LOCK_KEY})
        return True
    except OperationalError:
        s.rollback()
        return False


def _load_or_train(db: Session, signature: str) -> tuple[ContentModel, str]:
    """(model, how): "loaded" from the store, "trained" (and stored), or "trained-in-memory"."""
    from app.db.session import SessionLocal  # here, so tests that re-point the engine are respected

    if get_settings().embeddings_backend == "sentence-transformers":
        return fit_content_model(list(db.scalars(select(Book).order_by(Book.id)).unique())), "trained-in-memory"
    try:
        # A session of its own: storing a model must never commit (or roll back) the caller's work.
        with SessionLocal() as s:
            model = _load_artifact(s, signature)
            if model is not None:
                s.commit()
                return model, "loaded"
            locked = _training_lock(s)
            if locked:
                model = _load_artifact(s, signature)  # another instance may have trained it while we waited
                if model is not None:
                    s.commit()
                    return model, "loaded"
            books = list(s.scalars(select(Book).order_by(Book.id)).unique())
            model = fit_content_model(books)
            if not (locked and books and model.backend == "tfidf"):
                s.rollback()
                return model, "trained-in-memory"
            try:
                _save_artifact(s, signature, model)
                s.commit()
                return model, "trained"
            except SQLAlchemyError:
                s.rollback()
                logger.warning("could not store the content model; using it from memory", exc_info=True)
                return model, "trained-in-memory"
    except SQLAlchemyError:
        logger.warning("model store unavailable; training in memory", exc_info=True)
        return fit_content_model(list(db.scalars(select(Book).order_by(Book.id)).unique())), "trained-in-memory"


_cache: dict = {"sig": None, "model": None, "source": None}
_lock = threading.Lock()


def get_content_model(db: Session) -> ContentModel:
    """Cached model, reloaded or refitted whenever the catalogue changes."""
    count, last_update = db.execute(select(func.count(Book.id), func.max(Book.updated_at))).one()
    sig = artifact_signature(count, last_update)
    with _lock:
        if _cache["sig"] != sig or _cache["model"] is None:
            model, source = _load_or_train(db, sig)
            _cache.update(sig=sig, model=model, source=source)
            logger.info("content model ready", extra={"data": {"books": len(model.book_ids), "backend": model.backend,
                                                               "source": source}})
        return _cache["model"]


def loaded_state() -> dict:
    """What is in memory right now, without loading or training anything (for the health check)."""
    model = _cache["model"]
    return {"backend": model.backend if model else None, "source": _cache["source"],
            "books": len(model.book_ids) if model else 0}


def reset_cache() -> None:
    with _lock:
        _cache.update(sig=None, model=None, source=None)
