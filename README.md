# BookWorm

Book discovery, explainable recommendations, a reading assistant that manages your bookshelf, and a community
marketplace for second-hand copies with an honest fair-price estimate.

**Live:** https://book-wormai.vercel.app

BookWorm is built to run at **₹0**: an open-source stack, free tiers only, and no paid APIs. Every external service
is optional and has a working fallback. The app contains **real data only**: book metadata comes from Open Library
and Google Books, and users, ratings, reviews and listings come only from people using the app. Synthetic data
exists solely inside the test suite (`backend/tests/factories.py`).

| | |
|---|---|
| Frontend | React 19, TypeScript, Vite, Tailwind CSS 4, React Router 7 (data router, route-level code splitting), Vitest |
| Backend | Python 3.11, FastAPI, Pydantic 2, SQLAlchemy 2, Alembic, psycopg 3, httpx, Pillow |
| ML and agents | scikit-learn (TF-IDF), NumPy/SciPy, LangGraph; optional Groq, Hugging Face or Ollama for the assistant |
| Data | PostgreSQL on Neon in production, SQLite locally; photos in the database or Cloudinary |
| Hosting | Vercel (static web service and Python API service) |

---

## Contents

1. [Features](#features)
2. [Architecture](#architecture)
3. [Quick start](#quick-start)
4. [Configuration](#configuration)
5. [Reading assistant](#reading-assistant)
6. [Recommendations](#recommendations)
7. [Community marketplace and fair price](#community-marketplace-and-fair-price)
8. [Indian-language catalogue](#indian-language-catalogue)
9. [Book covers](#book-covers)
10. [Security](#security)
11. [API](#api)
12. [Database and migrations](#database-and-migrations)
13. [Deployment](#deployment)
14. [Testing and CI](#testing-and-ci)
15. [Legal pages](#legal-pages)
16. [Known limitations](#known-limitations)

---

## Features

* **Discovery:** search by title, author, ISBN, genre, publisher or keyword, with filters for genre, author,
  language, year, rating, pages, format and used availability. Books outside the catalogue are looked up live in
  Open Library and Google Books and added on request.
* **Natural-language search** with follow-up refinements ("shorter", "in Hindi", "cheaper copies").
* **Bookshelf** (want to read, currently reading, read, did not finish), progress, custom lists, goals and history.
* **Hybrid recommendations** with evidence-based explanations, cold-start handling and reader feedback.
* **Reading assistant:** a streaming chat assistant that can show, count, check, add, remove and update books on
  your shelf, recommend books, compare titles, find used copies and build reading plans.
* **Ratings and reviews** with helpful votes, reports and moderation. BookWorm ratings are always shown separately
  from external catalogue ratings.
* **Reading plans** with rescheduling and `.ics` calendar export, plus a to-do list.
* **Community marketplace:** sell a book with up to six validated photos, browse and filter listings, save
  favourites, and contact sellers through private inquiries. There are no payments, by design.
* **Fair-price estimate** from comparable community listings, which refuses to guess when data is thin.
* **Accounts:** email one-time-code sign-up, password or email-code sign-in, Google sign-in, password reset, and
  account deletion.
* **Admin dashboard** with moderation queue, audit log and recommendation metrics.

## Architecture

```
Browser ──► Vercel (region sin1, Singapore)
              ├─ web service:  frontend/  (Vite build, static, SPA fallback, immutable /assets cache)
              └─ api service:  backend/   (FastAPI app.main:app, Python serverless function)
                                  │
                                  ├─► Neon PostgreSQL (aws-ap-southeast-1, Singapore)
                                  ├─► Open Library / Google Books   (book metadata, cached in the database)
                                  └─► Groq → Hugging Face → Ollama  (assistant; optional, with fallbacks)
```

* `vercel.json` routes `/api/*` to the API service and everything else to the web service. The SPA fallback never
  rewrites `/assets/*`, so a stale chunk gets a real 404 and not `index.html`.
* **Backend layout:** `app/api` (routers), `app/agents` (assistant, LLM provider layer, bookshelf tools,
  used-book LangGraph workflow), `app/recommender`, `app/marketplace`, `app/services`, `app/repositories`,
  `app/models`, `app/integrations` (HTTP cache, metadata providers), `app/security`, `app/db`.
* **Frontend layout:** `src/routeTable.ts` declares every page once; `App.tsx` builds a `createBrowserRouter`
  data router with route-level `lazy` loading, a loading bar while the next page's code loads, and an
  `errorElement` on every route. Data fetching goes through `hooks/useApi` and `services/queryCache`, which key
  responses by URL and user and discard answers to requests that are no longer current.
* **Navigation:** the page changes only once its code has loaded, so the address bar and the page always agree.
  If a deployment has replaced the old page chunks, the app reloads once to fetch the new version; a second
  failure shows a manual reload button instead of looping.

### Technology stack

| Layer | What is used |
|---|---|
| Frontend | React 19, React Router 7 (data router), TypeScript 6, Vite 8, Tailwind CSS 4, lucide-react icons |
| Frontend checks | Vitest 5 with jsdom and Testing Library, oxlint, `tsc -b` |
| Backend | Python 3.12 on Vercel (`backend/.python-version`; CI and local tests use 3.11), FastAPI 0.143 on Starlette 1.7, Pydantic 2, Uvicorn |
| Data | SQLAlchemy 2.1, Alembic, PostgreSQL via psycopg 3 (SQLite for local development and tests) |
| Recommender | NumPy, SciPy and scikit-learn (TF-IDF content model, collaborative signals) |
| Assistant | Groq, Hugging Face and Ollama clients behind one provider layer; LangGraph for the used-book workflow |
| Auth | PyJWT (HS256) in an HttpOnly cookie, bcrypt password hashes, Google Identity Services |
| Hosting | Vercel (static web service and Python API service), Neon PostgreSQL |

### Integrations in use

| Service | Used for | Needs |
|---|---|---|
| Open Library | Book metadata, editions, work keys and covers | nothing |
| Google Books | Book metadata, descriptions, covers and Play Books prices | optional `GOOGLE_BOOKS_API_KEY` |
| Groq / Hugging Face / Ollama | Assistant replies (tried in `LLM_PROVIDER_ORDER`); the assistant still answers shelf and search requests without them | any one key or a local Ollama |
| Google sign-in | Signing in with a Google account | `GOOGLE_CLIENT_ID` |
| SMTP (e.g. Gmail) | One-time sign-up, sign-in and reset codes | `SMTP_*` |
| Cloudinary | Seller photo storage in production (local disk otherwise) | `CLOUDINARY_URL` |

There is no external marketplace integration: listings, prices and fair-price estimates come only from the
community marketplace.

## Quick start

```powershell
./scripts/setup.ps1          # Windows   (macOS/Linux: ./scripts/setup.sh)
```

Then, in two terminals:

```bash
cd backend  && .venv/Scripts/uvicorn app.main:app --reload --port 8000   # .venv/bin/... on macOS/Linux
cd frontend && npm run dev                                                # http://localhost:5173
```

The setup script installs dependencies, creates `backend/.env` with a random secret, applies migrations, and loads
the real starter catalogue (metadata fetched from Open Library and Google Books and committed in
`backend/app/db/seed_books.json`). No users, ratings or listings are created.

Useful commands (run from `backend/`):

```bash
python -m app.cli create-admin --email you@example.com --username yourname   # the only way to create an admin
python -m app.cli import-indian-catalogue      # add the verified Indian-language editions (see below)
python -m app.cli check-email --to you@example.com
python -m app.cli check-llm
python -m app.cli evaluate --k 10              # offline recommender evaluation
```

## Configuration

The backend reads `backend/.env`; every variable is documented in `backend/.env.example`. A missing optional key
only switches that integration off, and `/api/health` reports what is active.

| Variable | Purpose |
|---|---|
| `APP_ENV`, `APP_SECRET_KEY` | `production` requires a secret of at least 32 characters |
| `DATABASE_URL` | SQLite locally; the Neon connection string in production |
| `FRONTEND_ORIGIN` | CORS allow-list |
| `SMTP_*` | Email one-time codes (a free Gmail app password works) |
| `GOOGLE_CLIENT_ID` | Google sign-in |
| `LLM_PROVIDER_ORDER`, `GROQ_API_KEY`/`GROQ_MODEL`, `HF_TOKEN`/`HF_MODEL`, `OLLAMA_BASE_URL`/`OLLAMA_MODEL` | Assistant models, tried in order |
| `GOOGLE_BOOKS_API_KEY`, `GOOGLE_BOOKS_COUNTRY` | Google Books quota and the country for Play Books prices |
| `EMBEDDINGS_BACKEND` | `tfidf` (default) or `sentence-transformers` (optional, local only) |
| `REC_WEIGHT_*`, `REC_DIVERSITY_LAMBDA`, `REC_RECENCY_HALF_LIFE_DAYS` | Recommender weights (see [Recommendations](#recommendations)) |
| `DEFAULT_CURRENCY`, `FX_RATES_JSON` | Marketplace currency; cross-currency comparables only with an explicit rate |
| `IMAGE_STORAGE`, `CLOUDINARY_URL`, `MAX_UPLOAD_MB` | Where seller photos are stored |
| `ENABLE_API_DOCS` | `/api/docs` stays off unless this is `true` |

The frontend reads `frontend/.env` at build time (see `frontend/.env.example`): `VITE_API_BASE` (only when the API
is on another origin) and the `VITE_LEGAL_*` operator details for the legal pages.

## Reading assistant

`POST /api/assistant/chat/stream` answers with **Server-Sent Events** generated from the model's own stream, so
text appears while the model is still writing it. `POST /api/assistant/chat` returns the same reply as a single
JSON response.

**Event protocol:**

| Event | Data | Meaning |
|---|---|---|
| `start` | `{persisted}` | The stream is open; `persisted` says whether the turn will be saved (logged in) |
| `status` | `{text}` | What the assistant is doing ("Checking your bookshelf…") |
| `delta` | `{text}` | The next piece of reply text (Markdown) |
| `done` | `{conversation_id, reply, context, persisted}` | The complete reply; its text is authoritative |
| `error` | `{message, retry_after}` | Nothing could be answered; nothing was saved |

How it behaves:

* **One model call per message,** with failover between providers only before any text has been shown. If a
  provider drops mid-reply, the text already shown is kept and marked as cut off. When no model is available, real
  catalogue matches are shown (labelled), or the error event explains the outage.
* **The model writes text, then optional machine-readable trailers** (a book list after a marker, or a tool
  request). A parser holds back anything that could be the start of a marker, so trailers never flash on screen.
  Books the model names are looked up in the catalogue or live, and only books that really exist are shown as cards.
* **Turns are saved only when complete.** If the reader leaves or presses Stop, the server stops reading from the
  model, closes its database session and saves nothing. Both ASGI disconnect styles (an `http.disconnect` message,
  or a failed send) are handled.
* **The frontend** renders Markdown safely (React elements only, never raw HTML), shows a typing indicator and
  status, follows the reply only while you're at the end of the conversation, offers Stop and Retry, and ignores
  duplicate submissions.

**Bookshelf tools** are deterministic database operations, never model output:

| You say | Tool |
|---|---|
| "What books are currently in my bookshelf?", "What am I reading?", "Show my Hindi books" | show (with status and language filters, recently added) |
| "How many books are on my shelf?" | count |
| "Is Godaan on my bookshelf?", "Do I already own this?" | check |
| "Add Atomic Habits to my bookshelf", "Add it to currently reading" | add (catalogue first, then a live lookup) |
| "Remove Dune from my shelf", "Remove the second one" | remove |
| "Mark Dune as read" | update status |
| "Find books similar to my shelf" | similar books you don't own yet |

The reader's identity comes **only from the session cookie**. No user id from the request body, the client context
or the model is ever used. A write is reported as done only after the database commit succeeds; if it fails, the
reply says nothing changed. Ambiguous titles produce a short choice list ("the one by Bob Author", "the second one",
"never mind"), and nothing changes until the reader picks. The model may request `add_to_shelf` only when the
reader's own message explicitly asks for a shelf change.

## Recommendations

**Signals** (`app/recommender/signals.py`):

* An explicit rating *r* (1–5) becomes `1.5 × (r − 3) / 2`, a value from −1.5 to +1.5.
* An implicit interaction gets a fixed weight, for example save +1.0, finished +1.0, dismiss −0.7, not interested
  −1.5. Bookshelf status is kept in sync as one signal per book.
* A book marked as enjoyed during onboarding counts +1.2.
* Each event decays with age: `value × 0.5 ^ (age_days / half_life_days)` (60-day half-life by default). The
  decayed values are summed per user and book, then clipped to [−2, 3].

**Hybrid score:** `final(c) = Σ_s w_s · norm_s(c) / Σ_available w_s`. Each signal is normalised by min–max over
the candidates. A signal that is missing for a reader, or has no variance, is dropped and the remaining weights are
renormalised. The default weights are content 0.40, collaborative 0.25, popularity 0.15 and preference 0.20.

| Signal | How |
|---|---|
| Content | TF-IDF over title, authors, subjects, curated genres (weighted) and description, with Indic-aware tokens. The reader profile is the weighted sum of liked and disliked books plus stated interests and recent searches. |
| Collaborative | Item–item CF, used only once enough readers overlap (reliability rule); otherwise the UI says so. |
| Popularity | Bayesian-smoothed BookWorm ratings, falling back to external catalogue ratings. |
| Preference | Stated genres, authors, languages, themes and length, plus **implicit affinity**: authors whose books the reader rated highly, and languages other than the catalogue's main one that make up at least a quarter of what they liked. Implicit affinity can only raise a score. |

The result list is then shaped:

* **Diversity:** MMR re-ranking, `λ · final(c) − (1 − λ) · max similarity to the books already selected`, with a cap
  per author.
* **One work, one slot:** two editions of the same work, or the same book found through two catalogues, appear at
  most once. Another edition of a book the reader already has or dismissed is never recommended.
* **Exclusions:** books on the shelf, rated or dismissed are never recommended.
* **Cold start:** with no history, picks come from stated preferences and popularity, labelled as such.
* **Explanations** are built only from the signals that actually contributed, for example "Shares themes with
  'Dune' from your reading activity" or "By T. Author, whose books you've enjoyed".

**Persisted model:** the fitted TF-IDF model is stored in `model_artifacts` as compressed numpy arrays plus JSON
and read back with `allow_pickle=False`. It is keyed by a signature of the format version, the vectoriser
settings, the document builder version and the catalogue state.

* A fresh serverless instance loads the stored model instead of training.
* A Postgres advisory lock makes concurrent instances train once, while the others wait and load.
* A damaged artifact (checksum, shapes or values) is discarded and replaced.
* If the store itself is unavailable, the model is trained in memory.
* The three newest artifacts are kept.

**Evaluation** (`python -m app.cli evaluate`, and the admin dashboard) uses a temporal hold-out on real readers
only and reports precision, recall and NDCG@K, catalogue coverage, intra-list diversity, popularity concentration
and cold-start precision. Until enough readers exist it reports "Not enough evaluation data" rather than numbers.

## Community marketplace and fair price

The **internal community marketplace is the only marketplace.** No external marketplace is integrated, and a test
(`tests/test_no_external_marketplaces.py`) fails if one reappears in routes, settings, providers or source.
"New copy" offers show only Google Play Books prices that Google returns; nothing is scraped or invented.

**Identification** (`app/marketplace/identify.py`):

| Match | Confidence |
|---|---|
| ISBN found in the catalogue | 1.00 |
| ISBN resolved through Open Library or Google Books | 0.95 |
| Title (and author) fuzzy match in the catalogue | the match score *s*, accepted if *s* ≥ 0.80 |
| Title match from Open Library search only | 0.85 × *s* |

When the runner-up is a different work within 0.05 of the best match, the result is marked ambiguous and both are
shown.

**Fair price** (`app/marketplace/pricing.py`) comes from community listings only:

1. **Comparables** are validated listings priced in the target currency. Other currencies count only with an
   explicit `FX_RATES_JSON` rate.
2. **Tiers:** exact edition (ISBN), then the same work, then an approximate title match. The narrowest tier with at
   least three comparables is used.
3. **Calculation:** prices are normalised to a "Good" condition equivalent and weighted by recency (60-day
   half-life). The weighted 25th, 50th and 75th percentiles are then scaled back to the requested condition.
4. **Too few comparables:** the answer is **"Insufficient data to estimate reliably"**, with no range. A fair
   price is never fabricated.

Estimates describe asking prices, not completed sales.

**Listing quality** (`app/marketplace/quality.py`) is a 0–100 score:

| Part | Points |
|---|---|
| Completeness | 30 |
| Condition stated | 15 |
| Photos | 15 |
| Identification | 15 |
| Freshness | 10 |
| Seller history | 10 |
| Shipping known | 5 |

Flags describe missing or unusual information and never accuse a seller. Deals are ranked on price against the
estimate, quality and constraints, and a suspiciously cheap listing is not automatically ranked first.

## Indian-language catalogue

`backend/app/db/indian_catalogue.json` holds real Indian-language editions collected from Google Books and Open
Library by `python -m app.db.build_indian_catalogue`, and is committed so importing needs no network. Each record
keeps its sources' own identifiers: the Google volume id, and the Open Library edition and work keys.

A record is imported only if it passes `indian_catalogue.verify()`:

* the source itself states the edition's language, and it is an Indian language;
* text in that language's own script corroborates it, in the title, subtitle, description or an author's name;
  records whose metadata is entirely in Latin script can't be checked and are left out;
* at least one author is named, and it names someone: machine-generated series and placeholder bylines (such as
  "ಕನ್ನಡ ಬರಹಗಾರ", "Kannada writer") are left out;
* it has a stable identity: an ISBN-13 with a valid checksum, or the source's Google volume id.

The committed file holds **358 editions**: Hindi 60, Bengali 60, Tamil 40, Malayalam 40, Urdu 40, Telugu 27,
Kannada 25, Odia 25, Gujarati 20, Marathi 8, Punjabi 8, Sanskrit 3, Assamese 2. 130 have an ISBN-13; the rest are
identified by their Google volume id. Titles keep the source's wording; only marketing tails ("… - Gujarati eBook",
"… | Bengali Historical Novel | …") are cut, with the full source title kept in `source_title`.

```bash
python -m app.cli import-indian-catalogue                  # idempotent: known ISBNs and volume ids are matched
python -m app.db.build_indian_catalogue                    # rebuild from the sources (network; uses GOOGLE_BOOKS_API_KEY)
python -m app.db.build_indian_catalogue --refine           # re-apply the rules to the committed file, no network
```

Translations are recorded as such only when the source makes it clear, and Open Library work keys are linked only
for works originally written in that language. An English original is therefore never merged with its
translation. Language filters, script-aware search and author search all work on these records. The catalogue's
size per language is whatever passed verification (see the file's `report` section); it is not padded.

## Book covers

`GET /api/covers?url=…` serves covers from the catalogue's image hosts through BookWorm's own origin, cached by the
CDN for 30 days.

* **Allowed hosts:** only `covers.openlibrary.org`, `books.google.com`, `books.googleusercontent.com`, `archive.org`
  and its `*.us.archive.org` mirrors, over HTTPS on the default port, without credentials.
* **Redirects** are followed by hand (at most four), and every hop is checked again.
* **Resolved addresses** must all be public: no loopback, private, link-local or reserved ranges.
* **Responses** are limited to 2 MB within a 6-second timeout. They must be real images, identified by their first
  bytes and served as that type, with `nosniff` and a sandboxing CSP.
* **Missing covers:** Open Library's 1×1 "no cover" image becomes a 404, and the page shows its designed
  placeholder instead.
* **Cost:** no database connection and no login. Seller photos are served directly.

On the page, covers load lazily (the large cover on a book's page loads eagerly) and cards request the medium size.

## Security

These are practical protections, not a guarantee.

| Area | Measure |
|---|---|
| Passwords | bcrypt (cost 12) over a SHA-256 pre-hash; one bcrypt check even for unknown accounts |
| Email codes | 6 digits from `secrets`, 10-minute expiry, 5 guesses, stored only as HMAC-SHA256, resend cooldowns, per-IP limits |
| Sessions | Signed JWT in an `HttpOnly`, `SameSite=Lax` cookie (`Secure` in production); `token_version` revokes all sessions |
| CSRF | SameSite cookie plus a required `X-Requested-With` header on every state-changing `/api` request |
| Authorisation | Enforced server-side for every resource; admins are created only from the CLI; other users' records return 404 |
| Assistant | Identity from the session only; write tools need explicit intent and a commit before success is reported; client context reduced to known keys and integer ids; model text rendered as text |
| Input | Pydantic limits, ISBN checksums, control characters stripped, parameterised SQL only |
| Uploads | Size checked while streaming, decoded and re-encoded by Pillow (EXIF and GPS removed), random names, sandboxing CSP |
| Outbound requests | Cover proxy allow-list with per-hop and public-address checks; metadata providers over HTTPS with timeouts and caching |
| Headers and errors | `nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`; generic 500s, with traces and redacted secrets in logs only |
| Middleware | Pure ASGI (no response buffering), so streamed replies and disconnects pass straight through |

Known limitations: rate limits are in memory per server instance, there is no two-factor authentication, sessions
can be revoked only all at once, and the marketplace does not verify sellers, books or transactions.

## API

All endpoints live under `/api`. Interactive docs (`/api/docs`) are off unless `ENABLE_API_DOCS=true`.

| Group | Endpoints |
|---|---|
| Auth | `/auth/signup/{start,verify,complete}`, `/auth/login`, `/auth/login/code/{start,verify}`, `/auth/google`, `/auth/password/{forgot,reset}`, `/auth/session`, `/auth/logout` |
| Users | `/users/me` (GET, PATCH, DELETE), `/users/me/{avatar,password,preferences,reading-history,reset-recommendations}` |
| Books | `/books`, `/books/{id}`, `/books/{id}/{similar,editions,offers,reviews,interactions}`, `/books/nl-search`, `/books/compare`, `/books/import`, `/books/external-search`, `/books/facets` |
| Reading | `/bookshelf`, `/reading-lists`, `/reading-goals`, `/reading-history`, `/reading-plans` (incl. `generate`, `reschedule`, `calendar.ics`), `/todos` |
| Recommendations | `/recommendations`, `/recommendations/{feedback,explain-settings,metrics,evaluate,recompute}` |
| Assistant | `/assistant/chat`, `/assistant/chat/stream` (SSE), `/assistant/conversations`, `/assistant/status` |
| Marketplace | `/marketplace/listings` (CRUD, images, favourite, inquiries, report, mark-sold), `/marketplace/search-used-books` (+ `/stream`), `/marketplace/estimate-price`, `/marketplace/compare-listings`, `/marketplace/seller-dashboard`, `/marketplace/sellers/{id}` |
| Admin | `/admin/{overview,users,books,listings,reviews,reports,audit-log}` |
| Other | `/health` (cheap: never loads or trains a model), `/covers` |

## Database and migrations

Alembic migrations live in `backend/alembic/versions`. Every migration is reversible, and schema changes are
additive. Tables and production rows are not dropped: tables left by removed features (`ebay_accounts`,
`ebay_publications`, `cached_external_listings`) stay in place, unused.

The latest migration, `c4d7e2a9f1b3`, adds `model_artifacts` and the `(user_id, updated_at)` index on
`bookshelf_entries`.

```bash
cd backend
python -m alembic upgrade head                        # local database
python -m alembic upgrade b8e1f3a7c9d2:head --sql     # SQL to review and apply elsewhere
```

For production, create a Neon branch first as a backup, apply the SQL in one transaction, and check
`alembic_version`.

## Deployment

Production runs on **Vercel** as two services from `vercel.json` (web and api) and uses **Neon** for PostgreSQL.

* **Region:** functions run in `sin1` (Singapore), next to the Neon database in `aws-ap-southeast-1`. Neon has no
  Mumbai region, so this is the closest pairing for Indian readers that keeps every database query in-region.
* **Connections:** a small SQLAlchemy pool with `pool_pre_ping` and recycling before Neon's idle timeout.
  Per-request freshness checks are single queries; the health check never trains a model.
* **Static files:** `/assets/*` are served with `Cache-Control: immutable` for a year. Covers are cached by the CDN.
* **Deploying:** a push to `main` deploys production. `vercel deploy --prod` from the repository root does the same
  manually.
* **Environment variables** are set in the Vercel dashboard for the API service (the backend variables above) and
  at build time for the web service (`VITE_*`).

Steps that can only be done in a dashboard:

* Set or remove environment variables, then redeploy.
* Fill in the `VITE_LEGAL_*` values once the operator's details are confirmed.
* Rotate keys, if needed, in the provider's console.

## Testing and CI

```bash
cd backend  && python -m pytest -q        # temporary SQLite database, no network, no LLM
cd backend  && ruff check app tests alembic
cd frontend && npm test && npm run lint && npm run typecheck && npm run build
```

Set `TEST_DATABASE_URL=postgresql+psycopg://…` (an empty, disposable database) to run the backend suite against
PostgreSQL.

GitHub Actions (`.github/workflows/ci.yml`) runs on every push to `main` and every pull request:

* lint, then the backend suite on both SQLite and a PostgreSQL 16 service container;
* the migration chain (upgrade, downgrade, upgrade, downgrade to base);
* the frontend lint, type check, tests and production build.

## Legal pages

`/terms`, `/privacy` and `/contact` read the operator's details from the `VITE_LEGAL_*` build variables. Until
they are set, each page shows a clearly marked placeholder. No contact details, organisation, address or grievance
officer are invented, and the pages make no claim of legal compliance. Have them reviewed before relying on them.

## Known limitations

* **Starts empty by design.** With no invented data, there are no listings, BookWorm ratings or price estimates
  until real people list and rate books.
* **Fair prices need community data:** "Insufficient data" is the honest answer until at least three comparable
  listings exist.
* **New-copy prices** appear only when Google returns a Play Books price.
* **Google Books** without a key shares a public quota that is often exhausted; Open Library still works.
* **The Indian-language catalogue** is limited to what the sources describe verifiably: Marathi, Punjabi,
  Sanskrit and Assamese have few records, because most of what the sources list for them carries no text in the
  language's own script to check against. Descriptions and categories are the sources' own, uneven in quality.
* **Rate limiting** is per server instance and resets when a new instance starts.
* **The content model** is a dense matrix in memory; past a few thousand books it should move to a sparse or
  approximate index.
