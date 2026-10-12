# BookWorm: The Complete Project Guide

> **Live site:** https://book-wormai.vercel.app
> **Source:** https://github.com/diyabhattacharjee-git/Book-Worm_AI
> **Running cost:** ₹0 (open-source stack + free tiers)

This guide covers what BookWorm is, how it was built and deployed, why each technology was chosen, how the AI parts
work (agents, retrieval-grounded generation, recommendations, price intelligence), every page in the app, how it
compares with existing systems, and what to build next. The last section has answers to common interview questions.

---

## Table of contents

1. [BookWorm at a glance](#1-bookworm-at-a-glance)
2. [The problem and who it is for](#2-the-problem-and-who-it-is-for)
3. [What happened: the project story](#3-what-happened-the-project-story)
4. [How the whole system works](#4-how-the-whole-system-works)
5. [Why this tech stack](#5-why-this-tech-stack)
6. [Agentic AI: how agents are applied](#6-agentic-ai-how-agents-are-applied)
7. [RAG: how retrieval-grounded generation is implemented](#7-rag-how-retrieval-grounded-generation-is-implemented)
8. [The recommendation engine](#8-the-recommendation-engine)
9. [Second-hand price intelligence](#9-second-hand-price-intelligence)
10. [Full working structure (code, data, API)](#10-full-working-structure-code-data-api)
11. [Every page and how it works](#11-every-page-and-how-it-works)
12. [Key user journeys end to end](#12-key-user-journeys-end-to-end)
13. [Security and privacy](#13-security-and-privacy)
14. [Design principles: real data only, ₹0, honest AI](#14-design-principles-real-data-only-0-honest-ai)
15. [How it is better than existing systems](#15-how-it-is-better-than-existing-systems)
16. [Benefits](#16-benefits)
17. [Testing and quality](#17-testing-and-quality)
18. [Honest limitations](#18-honest-limitations)
19. [Next improvements (roadmap)](#19-next-improvements-roadmap)
20. [Questions and answers (interview prep)](#20-questions-and-answers-interview-prep)
21. [Glossary](#21-glossary)

---

## 1. BookWorm at a glance

BookWorm is a full-stack web app for readers. It brings together four things that usually live in separate apps:

| Area | What BookWorm does |
|---|---|
| **Discover** | Search a real book catalogue by title, author, ISBN, genre or a plain-English description ("a short inspiring book for the weekend") |
| **Recommend** | Personalised recommendations that explain *why* each book was suggested, from a hybrid engine |
| **Organise** | Bookshelf, reading lists, goals, history, and reading plans that can be exported to your calendar |
| **Buy & sell second-hand** | A community marketplace plus an **agentic deal finder**. It identifies the book, gathers listings, filters out bad ones, estimates a fair price, scores quality and ranks deals, and shows its evidence at every step |

On top sits a **conversational reading assistant** that uses all of the above as tools.

| Fact | Value |
|---|---|
| Frontend | React 19 + TypeScript + Vite + Tailwind CSS v4: 25 pages, ~5,900 lines |
| Backend | Python 3.12 + FastAPI: ~118 API endpoints, ~10,300 lines |
| Database | PostgreSQL on Neon (production), SQLite (local): 34 tables, Alembic migrations |
| AI | LangGraph workflow, tool-using assistant, TF-IDF semantic search, hybrid recommender; optional Groq / Hugging Face / Ollama LLMs |
| Tests | 98 backend tests (pytest) + 13 frontend tests (Vitest), all offline |
| Hosting | Vercel (Hobby, free) using Vercel *Services*: one project, two services, one domain |
| Catalogue | 70 real books with metadata from Open Library / Google Books; no fake users, ratings or listings |

---

## 2. The problem and who it is for

Readers, especially students in India on a budget, face three separate problems:

1. **"What should I read next?"** Store recommendations are tuned to sell, rarely explain themselves, and ignore
   what *you* said you like.
2. **"Is this second-hand price fair?"** Classifieds apps list used books but give no idea of a reasonable price,
   no check that a listing is really the same edition, and no warning when a deal looks too good to be true.
3. **"How do I actually finish it?"** Reading goals and plans live in yet another app.

BookWorm solves all three in one place and stays honest about it:

- Every recommendation comes with evidence-based reasons ("Shares themes with *Clean Code*, which you rated 5★").
- Every price estimate shows its comparables and confidence, and says **"Insufficient data to estimate reliably"**
  instead of guessing.
- The AI never invents books, prices, shipping costs or links.

**Users:** readers (discover, organise, plan), buyers (find fair used copies), sellers (list books, answer
inquiries) and administrators (moderation, recommender evaluation).

---

## 3. What happened: the project story

### Phase 1: Building the product (Oct 2026)

The app was built as a portfolio / placement project with a strict **₹0 budget**. Key decisions:

1. **Open-source stack only.** Every paid service is optional, and each has a free fallback (Section 5).
2. **Deterministic first, AI second.** Search, ranking, pricing and recommendations are plain, testable Python
   (scikit-learn, NumPy). LLMs are an optional layer that can only *route* requests or *rephrase* answers, and their
   output is validated. Without any API key the whole app still works.
3. **Real data only.** An early version had sample users, ratings and listings for demos. This was removed
   entirely: the catalogue is 70 real books fetched from Open Library / Google Books, and everything else
   (ratings, reviews, listings) comes only from real users. Synthetic data exists **only inside the test suite**.
4. **No technical internals shown to end users.** Model names, "TF-IDF", "deterministic" and similar wording stay in
   docs and the admin dashboard, never in the reader-facing UI.
5. **Accounts with real verification.** Email one-time codes for sign-up, passwordless sign-in and password reset,
   plus Google sign-in.

Commit: `BookWorm: AI book discovery, recommendations and fair-price second-hand marketplace`.

### Phase 2: Database in the cloud

The project was linked to a **Neon** serverless PostgreSQL project ("Book Worm"). Migrations were applied and the
real catalogue loaded with `python -m app.cli seed`. Commit: `Link Neon project`.

### Phase 3: Completion audit and fixes (12 Oct 2026)

A full inspection ran the complete test suites (all green) and then looked for *functional* gaps:

| Finding | Why it mattered | Fix |
|---|---|---|
| **Photos would vanish on Vercel.** Uploads went to local disk; Vercel's disk is temporary and read-only, and Cloudinary was not configured | Sellers' photos and avatars would break on the live site | New **database image storage**: with `IMAGE_STORAGE=auto`, photos are stored in Postgres on Vercel and served from `/api/media/...` (new `stored_images` table + migration). Cloudinary remains optional |
| Leftover "Sample listing" badges, demo stats and a "sample (demo) listings" sentence | Broke the real-data-only rule | Removed from UI and agent summaries |
| Technical wording in tooltips ("documented formula…", "rule-based heuristic", "title open library") | Exposed internals to users | Replaced with plain language |
| Stale README claims ("no password-reset email", "local disk storage") | Wrong documentation | Corrected |

### Phase 4: Deploying for real, and fixing a live outage

When the Vercel project was inspected, the **live site was already broken**: pages loaded, but every API call
returned `FUNCTION_INVOCATION_FAILED`.

**Diagnosis (from Vercel runtime logs):**

```
File "/var/task/app/main.py", line 78, in create_app
    upload_dir.mkdir(parents=True, exist_ok=True)
OSError: [Errno 30] Read-only file system: '/var/task/uploads'
```

A Vercel environment variable `UPLOAD_DIR=./uploads` made the API try to create a folder on Vercel's read-only disk
during import, so the Python function crashed before it could serve any request.

**Fixes:**
1. **Code:** on Vercel, uploads always go under `/tmp` whatever `UPLOAD_DIR` says (with a regression test).
2. **Environment:** removed `UPLOAD_DIR` and the local-only `OLLAMA_BASE_URL`; forced `ENABLE_API_DOCS=false`;
   set `FRONTEND_ORIGIN` to the live URL.
3. **Git hygiene:** the Vercel CLI had added `.env*` to `.gitignore`, which would hide the `.env.example` templates;
   an exception was added.

After redeploying, `/api/health` reported `status: ok`, database ok and Groq LLM active, and a smoke test of every
main page and key endpoint passed.

### Phase 5: Preparing eBay integration

The eBay keys in the local `.env` were **Sandbox** keys. They authenticate, but Sandbox returns only eBay's fake
test items (and returned 0 books), so they were deliberately **not** put on the live site. To unlock **Production**
keys, eBay requires apps to accept *Marketplace Account Deletion* notifications. A compliant endpoint was built:

- `GET /api/ebay/account-deletion?challenge_code=…` returns `{"challengeResponse": sha256(code + token + endpoint)}`
- `POST /api/ebay/account-deletion` deletes that seller's cached eBay listings and returns 204

It was deployed and verified live (the challenge hash matched exactly). The remaining step is registering the
endpoint in the eBay developer portal and adding Production keys (see [DEPLOYMENT.md](DEPLOYMENT.md#ebay-listings-free)).

### Lessons learned

- **Serverless means a read-only disk.** Anything written at import time must go to `/tmp` or external storage.
- **Read the runtime logs first.** The traceback pointed straight at the cause.
- **"Sensitive" env vars can't be read back**, so verify production configuration by behaviour (`/api/health`).
- **Test data is not real data.** Sandbox APIs are for development, not for a product that promises real listings.

---

## 4. How the whole system works

### 4.1 Architecture

```mermaid
flowchart TB
    subgraph Browser
        UI[React 19 SPA<br/>25 pages, lazy-loaded]
    end
    subgraph Vercel["Vercel (one project, one domain)"]
        WEB[web service<br/>static Vite build on CDN]
        API[api service<br/>FastAPI on Python Functions]
    end
    subgraph Data
        NEON[(Neon PostgreSQL<br/>34 tables + photos)]
    end
    subgraph External["Optional free integrations"]
        OL[Open Library]
        GB[Google Books]
        GROQ[Groq LLM]
        HF[Hugging Face]
        EBAY[eBay Browse API]
        SMTP[Gmail SMTP]
        GOOG[Google Sign-In]
    end
    UI -->|"/ (pages, assets)"| WEB
    UI -->|"/api/* (JSON, cookies)"| API
    API --> NEON
    API -.-> OL & GB & GROQ & HF & EBAY & SMTP & GOOG
```

`vercel.json` defines two **Services**. Requests to `/api/...` reach FastAPI with the path unchanged; everything else
is served by the React app, which handles client-side routing. Because both share **one origin**, the session cookie
works without cross-site cookie problems or CORS complexity.

### 4.2 Backend layers

```
api/            HTTP only: validation, auth checks, response shaping
services/       business logic: catalogue import, NL search, listings, uploads, reading plans, mail, OTP
repositories/   catalogue queries (search, filters, aggregates)
recommender/    signals → content + collaborative + popularity → hybrid ranking → evaluation
marketplace/    providers, identification, validation/dedup, pricing, quality, ranking
agents/         LangGraph used-book workflow, intent agent, reading assistant, LLM provider chain
integrations/   Open Library, Google Books, eBay (cached, time-limited, optional)
security/       password hashing, signed session cookies, CSRF check, security headers, Google token check
models/ + db/   SQLAlchemy 2 models, Alembic migrations, real-catalogue seed
```

Routes stay thin and the logic lives in services, so features are reusable: the assistant calls the same search,
recommendation and deal-finder code as the pages do.

### 4.3 A request, end to end

Example: a signed-in user opens **For You**.

1. The browser requests `/for-you`; the Vercel CDN serves the SPA shell, and React lazy-loads the page.
2. The page calls `GET /api/recommendations` with the `HttpOnly` session cookie.
3. FastAPI verifies the signed JWT and its `token_version`, then loads the user.
4. `recommender.service` reuses a cached hybrid model, or **refits automatically** if ratings, shelf, preferences
   or the catalogue changed since the last fit.
5. It scores candidates, applies diversity (MMR), builds evidence-based reasons, and logs recommendation events.
6. The JSON response renders as book cards with "why" text and *More like this / Fewer like this* buttons.
   Feedback changes the user's signals, so the next request refits.

---

## 5. Why this tech stack

Every choice had to meet four constraints: **₹0 cost**, **runs fully offline**, **production-grade**, and
**good for learning and showing in interviews**.

### Frontend

| Choice | Why | Alternatives considered |
|---|---|---|
| **React 19 + TypeScript** | Industry standard; types catch API-contract mistakes at compile time; huge ecosystem | Vue, Svelte: fine, but React is most in demand for placements |
| **Vite 8** | Very fast dev server and builds; first-class TS; tiny config | Create React App (deprecated), Next.js (SSR not needed for an app behind login, and it adds server cost/complexity) |
| **Tailwind CSS v4** | Consistent design system without writing CSS files; small production CSS | CSS modules, MUI (heavier, generic look) |
| **React Router 7** | Lazy-loaded routes = small initial bundle; route guards for auth/admin | TanStack Router |
| **Lucide icons** | Free, tree-shakeable SVG icons | Font Awesome |
| **Vitest + Testing Library** | Same config as Vite; tests behaviour the way users see it | Jest |

### Backend

| Choice | Why | Alternatives considered |
|---|---|---|
| **Python** | The ML/AI ecosystem (scikit-learn, NumPy, LangGraph, LLM SDKs) is Python-first | Node.js: weaker ML tooling |
| **FastAPI** | Async, fast, automatic validation via Pydantic, typed request/response models, OpenAPI docs for developers | Django (heavier, ORM/admin not needed), Flask (no built-in validation) |
| **Pydantic 2** | Validates every input and **every LLM output** (e.g. the assistant's tool choice) | Manual checks |
| **SQLAlchemy 2 + Alembic** | Same code runs on SQLite (local, zero setup) and PostgreSQL (production); versioned migrations | Raw SQL, Prisma |
| **PyJWT + bcrypt** | Standard, auditable auth primitives; no paid auth provider | Auth0/Clerk (paid tiers, external dependency) |
| **httpx** | Timeouts and connection handling for external APIs | requests |
| **Pillow** | Validates and re-encodes uploads (strips EXIF/GPS, blocks fake images) | Trusting file extensions (unsafe) |

### AI / ML

| Choice | Why | Alternatives considered |
|---|---|---|
| **scikit-learn TF-IDF** | Fitted on the real catalogue in milliseconds, no GPU, no API cost, explainable (shared terms) | Paid embedding APIs (cost), large local models (RAM) |
| **Optional sentence-transformers** | Better semantics when RAM allows (`EMBEDDINGS_BACKEND=sentence-transformers`); falls back automatically | — |
| **LangGraph** | Explicit, typed, testable multi-step agent graph with conditional routing and streaming | A single "do everything" LLM prompt (unreliable, untestable), CrewAI/AutoGen (heavier, less control) |
| **Groq → Hugging Face → Ollama chain** | Free tiers / local; tried in order with cooldowns on failure, so a quota error never breaks the app | OpenAI (paid) |

### Data and hosting

| Choice | Why | Alternatives considered |
|---|---|---|
| **Neon PostgreSQL** | Free serverless Postgres; wakes on demand; pooled connections suit serverless functions | Supabase (also good), Render Postgres (free DB expires) |
| **SQLite locally** | Zero setup for developers and tests | Docker Postgres (extra setup) |
| **Vercel Services (Hobby)** | Free; one project hosts both the static frontend (CDN) and the FastAPI backend on the same domain; deploys from CLI or git | Render (free web services sleep, and its free tier blocks SMTP), Railway (no free tier) |
| **Photos in Postgres (on Vercel)** | No extra account needed; images are re-encoded to ≤1600 px, so 0.5 GB holds thousands | Cloudinary (still supported, optional), Vercel Blob |
| **Open Library + Google Books** | Free, real book metadata and covers | Scraping (against terms, fragile) |
| **Gmail SMTP app password** | Free email for one-time codes | SendGrid/Mailgun (limited or paid) |

---

## 6. Agentic AI: how agents are applied

BookWorm uses agents **where they add value and can be controlled**: multi-step tasks that need decisions, tools and
evidence. It has two agentic systems and one shared LLM layer.

### 6.1 What "agentic" means here

An agent **perceives** a request, **decides** which actions/tools to use, **acts** on real data, **observes**
results, and **routes** its next step based on those results, with guardrails. BookWorm implements:

| Agentic capability | Where |
|---|---|
| Intent understanding | `agents/intent.py`: budget vs asking price, ISBN, condition, city, delivery, title |
| Tool selection | `agents/assistant.py`: picks one of 9 tools per message |
| Multi-step planning with state | `agents/used_book_graph.py`: 8-node LangGraph with typed shared state |
| Conditional routing | Graph edges skip to *explain* when no book is identified or no listings are found |
| Parallel tool execution | Community + eBay providers searched concurrently with a shared 12 s deadline |
| Memory (multi-turn) | Assistant keeps `last_search` and `last_book_ids`, so "shorter", "compare the top two" and "save the first one" work |
| Self-reporting / observability | Every node emits running/completed events, timing, method and errors (streamed live to the UI) |
| Guardrails | Validated LLM outputs, write tools need explicit user intent, retrieved text never reaches the router |

### 6.2 Agent 1: the used-book deal finder (LangGraph)

This is the project's flagship agentic workflow.

```mermaid
flowchart LR
    U[1. understand<br/>intent agent] -->|book named| I[2. identify]
    U -->|no book| X[8. explain]
    I --> S[3. search<br/>community + eBay<br/>in parallel]
    S -->|no listings| X
    S --> V[4. validate<br/>& dedupe]
    V -->|nothing relevant| X
    V --> E[5. estimate<br/>fair price]
    E --> Q[6. score<br/>listing quality]
    Q --> R[7. rank deals]
    R --> X
```

| Node | What it does | Tools / data | LLM? |
|---|---|---|---|
| **understand** | Extracts title, author, ISBN (checksum-validated), budget, condition, city, delivery, intent | Regex rules + catalogue title matching | Optional: fills gaps only; every word/number must appear in the user's text |
| **identify** | Finds the exact book with a confidence score (1.00 ISBN, fuzzy title ≥ 0.80); flags ambiguity | Catalogue, Open Library, Google Books (imports if missing) | No |
| **search** | Queries all providers in parallel; one failing provider never discards others | Community DB, eBay Browse API | No |
| **validate** | Classifies each listing as exact / same work / approximate / unmatched; drops companion products (summaries, workbooks); dedupes | Rules | No |
| **estimate** | Fair asking-price range from comparables with confidence; refuses when data is thin | Weighted percentiles | No |
| **quality** | 0–100 listing quality score with neutral flags | Rules | No |
| **rank** | Deal score = value + condition + quality + edition match + delivery fit + freshness; suspicious bargains are not auto-ranked first | Rules | No |
| **explain** | Human summary of the result | Structured facts | Optional: rephrase only; every number must exist in the facts, no links, length-capped |

**How LangGraph is used technically:**
- `StateGraph(UsedBookState)` with a `TypedDict` state; `errors` and `trace` use `Annotated[list, operator.add]`
  reducers, so each node appends rather than overwrites.
- `add_conditional_edges` implements the early exits.
- Each node is wrapped by a `@step` decorator that emits a "running" event via `get_stream_writer()`, times the
  node, logs it, and turns exceptions into an `errors` entry. **One failing step degrades the result instead of
  crashing the workflow.**
- `POST /api/marketplace/search-used-books/stream` streams NDJSON events, so the UI shows each step running and
  completing, with its duration and whether rules or an LLM produced it.

### 6.3 Agent 2: the conversational reading assistant (tool-using agent)

```mermaid
flowchart TB
    M[User message] --> C{Rules classifier}
    C -->|clear intent| T[Tool]
    C -->|unclear| L{LLM router<br/>optional}
    L -->|valid JSON tool choice<br/>read-only tools only| T
    L -->|fails / invalid| D[Default: search_books]
    D --> T
    T --> R[(Real data:<br/>catalogue, recommender,<br/>marketplace graph)]
    R --> F[Structured result + cards]
    F --> P{Optional LLM phrasing}
    P -->|passes validation| O[Answer]
    P -->|adds numbers/titles/links| O2[Use original text]
```

**Tools (9):** `search_books`, `refine_search`, `recommend`, `similar_books`, `compare_books`, `find_used_copy` (runs the
whole LangGraph above as a sub-agent), `save_to_wishlist`, `create_reading_plan`, `help`.

**Routing strategy: rules first, LLM second.** Clear requests ("compare X and Y", "books like Dune") are classified
by regex rules instantly and for free. Only ambiguous messages go to the LLM router, whose JSON answer is validated
by a Pydantic `ToolCall` model. If it is invalid or the LLM is down, the assistant falls back to search.

**Safety by design:**
- The router sees **only the user's message**, never book descriptions or listing text, so text planted in a
  listing cannot hijack tool selection (prompt-injection defence).
- **Write tools** (save, create plan) can never be chosen by the LLM; they need explicit intent in the current
  message *and* a logged-in user.
- LLM phrasing is rejected if it introduces any number, quoted title or URL not present in the retrieved facts.

**Multi-turn memory:** the conversation context stores the last parsed search and the last shown book IDs, so
follow-ups like *"shorter"*, *"more technical"*, *"compare the top three"* or *"save the first one to my wishlist"*
resolve against what the user just saw.

### 6.4 The LLM provider layer (`agents/llm.py`)

- Tries **Groq → Hugging Face → Ollama** in the configured order; only configured providers are used.
- On failure a provider is put on **cooldown** (90 s; 1 hour for auth/credit errors) and the next is tried.
- If none work, callers fall back to deterministic logic; the app never breaks because of an LLM.
- LLM output is always treated as **untrusted input** and validated by the caller.

---

## 7. RAG: how retrieval-grounded generation is implemented

### 7.1 The honest answer first

BookWorm uses **retrieval-grounded generation**, the core idea of RAG (*retrieve real data first, then generate an
answer grounded in it*), but **not** the textbook "embed documents → vector DB → stuff chunks into a long LLM
prompt" pipeline. This was a deliberate choice: the catalogue is small and structured, the budget is ₹0, and the main
goal is **zero hallucination**.

### 7.2 The three RAG stages in BookWorm

```mermaid
flowchart LR
    Q[User query] --> P[Parse constraints<br/>pages, language, level,<br/>'similar to X']
    P --> R1[Retrieve: semantic<br/>TF-IDF / embeddings<br/>cosine similarity]
    P --> R2[Retrieve: lexical<br/>keyword relevance]
    P --> R3[Retrieve: quality<br/>Bayesian rating]
    R1 & R2 & R3 --> H[Hybrid score<br/>0.60 sem + 0.25 lex<br/>+ 0.15 quality]
    H --> A[Augment: structured facts<br/>titles, reasons, prices]
    A --> G[Generate: template answer<br/>+ optional LLM rephrase]
    G --> V{Grounding check}
    V -->|ok| OUT[Answer with book cards]
    V -->|ungrounded| OUT2[Fallback to template]
```

| RAG stage | Textbook RAG | BookWorm |
|---|---|---|
| **Index** | Chunk documents, embed into a vector DB | Each book becomes a document (title, subtitle, authors, subjects, genres ×3, up to 2,500 chars of description); a `TfidfVectorizer(ngram_range=(1,2), sublinear_tf=True)` is **fitted on the catalogue**; optional MiniLM sentence embeddings |
| **Retrieve** | Top-k nearest chunks | **Hybrid retrieval:** `0.60 × semantic cosine + 0.25 × lexical + 0.15 × quality (+0.10 level match)`, after hard filters parsed from the sentence (≤ N pages, language, beginner/advanced, "similar to <title>") |
| **Augment** | Paste chunks into the prompt | Retrieved rows become **structured facts** (titles, reasons, prices, confidence), not free text |
| **Generate** | LLM writes the answer from context | A deterministic template writes the answer; an optional LLM may **rephrase** it |
| **Ground / verify** | Often none | **Automatic grounding check:** reject the LLM text if it adds numbers, quoted titles or URLs not in the facts; then use the template |

### 7.3 Where retrieval grounding appears

1. **Smart Search** (`services/nl_search.py`): natural-language queries such as *"a short inspiring book for the
   weekend"* or *"something like Dune but shorter"*, with conversational refinements.
2. **Assistant** (`agents/assistant.py`): every tool retrieves from the real catalogue, recommender or marketplace
   before answering; the assistant never invents a book.
3. **Deal finder explanation** (`used_book_graph.py`): the summary is generated from computed facts (listing count,
   prices, estimate range); an LLM may rephrase it only if every number matches.
4. **Book metadata retrieval** (`integrations/metadata.py`): missing books are retrieved from Open Library / Google
   Books by ISBN and imported, so answers are grounded in real external records.

### 7.4 Why not a classic vector-DB RAG?

| Concern | Classic RAG | BookWorm's approach |
|---|---|---|
| Hallucination | LLM can still invent details from loosely related chunks | Answers come from structured records; LLM output is verified or discarded |
| Cost | Embedding API + vector DB + LLM tokens per query | ₹0: TF-IDF fits in milliseconds; LLM optional |
| Latency | Embedding + vector search + long generation | Mostly in-process NumPy; serverless-friendly |
| Explainability | "The model said so" | Each result has reasons (shared subjects, rating, level match) |
| Offline | Needs model/API | Works fully offline |

### 7.5 How to upgrade to full RAG (planned)

1. Enable the **pgvector** extension on Neon (free) and store MiniLM embeddings per book and per review chunk.
2. Retrieve top-k chunks of descriptions **and real user reviews** for open questions ("Is *Sapiens* hard for a
   beginner?").
3. Generate an answer with an LLM, with **citations** to the book/review IDs used.
4. Keep the existing grounding check: every claim must map to a cited chunk; otherwise answer from templates.

---

## 8. The recommendation engine

Code: `backend/app/recommender/`. No LLM is involved in ranking. Full formulas are in [RECOMMENDER.md](RECOMMENDER.md).

```mermaid
flowchart LR
    S[Signals<br/>ratings, saves, shelf,<br/>views, dismissals,<br/>onboarding] --> CB[Content-based<br/>TF-IDF profile cosine]
    S --> CF[Item-item collaborative<br/>shrunk cosine]
    S --> PO[Popularity<br/>Bayesian average]
    PR[Stated preferences<br/>genres, authors,<br/>language, length] --> PF[Preference score]
    CB & CF & PO & PF --> HY[Hybrid: weighted min-max<br/>0.40 / 0.25 / 0.15 / 0.20]
    HY --> MMR[MMR diversity λ=0.8<br/>+ max 2 per author]
    MMR --> EX[Evidence-based reasons]
```

- **Signals** carry weights (rating 5★ = +1.5, "not interested" = −1.5, read = +1.5, view = +0.3) and **decay with
  age** (half-life 60 days), so recent tastes matter more.
- **Content-based:** your profile is the signal-weighted sum of the vectors of books you interacted with, plus your
  stated preferences and recent searches.
- **Collaborative filtering** is only used when it is **reliable** (≥ 5 users with ≥ 3 signals). Otherwise its weight
  is 0 and the UI says so; no fake "people also liked".
- **Popularity** uses a Bayesian average so a single 5★ rating can't top the chart.
- **Diversity:** Maximal Marginal Relevance stops lists from being ten near-identical books.
- **Explanations** are built only from signals that actually contributed.
- **Cold start:** new users get optional onboarding (skippable); new books work immediately through content similarity.
- **Evaluation** (admin): temporal hold-out, Precision@K, Recall@K, NDCG@K, coverage, diversity and popularity
  concentration. Shows **"Not enough evaluation data"** until ≥ 5 real readers qualify, so no numbers are invented.

---

## 9. Second-hand price intelligence

Code: `backend/app/marketplace/`. Full formulas are in [MARKETPLACE_INTELLIGENCE.md](MARKETPLACE_INTELLIGENCE.md).

1. **Comparables** in the same currency only (no silent currency mixing).
2. **Tiers:** exact edition → same work → approximate; the narrowest tier with ≥ 3 listings is used.
3. **Condition normalisation** to a "Good" equivalent (Like New 1.15, Very Good 1.05, Good 1.00, Acceptable 0.85,
   Poor 0.65), weighted by recency.
4. **Weighted 25th / 50th / 75th percentiles** give the fair range; with few comparables the band widens.
5. **Confidence** (high / medium / low) from tier, sample size and price spread.
6. **Leave-one-out verdicts:** each listing is judged against the others, never against itself.
7. **Refusal:** with < 3 comparables the answer is *"Insufficient data to estimate reliably"*, unless the user
   gives a new-copy price for a clearly labelled rough guide.

It always states that these are **asking prices, not completed sales**.

---

## 10. Full working structure (code, data, API)

### 10.1 Repository layout

```
book-worm/
├── vercel.json                 # Vercel Services: web (frontend/) + api (backend/), /api/* → FastAPI
├── .vercelignore               # never upload secrets, tests, docs, local DBs
├── neon.ts / .neon             # Neon project link
├── docker-compose.yml          # optional local containers
├── scripts/setup.ps1|.sh       # one-command local setup
├── docs/                       # ARCHITECTURE, RECOMMENDER, MARKETPLACE_INTELLIGENCE, SECURITY, DEPLOYMENT, API, this guide
├── backend/
│   ├── requirements.txt        # runtime deps (kept small for the serverless bundle)
│   ├── requirements-ml.txt     # optional sentence-transformers
│   ├── requirements-dev.txt    # pytest etc.
│   ├── alembic/versions/       # 3 migrations: initial schema, email-OTP auth, stored images
│   ├── app/
│   │   ├── main.py             # app factory, middleware, routers, /api/health, /api/media
│   │   ├── cli.py              # init-db, seed, create-admin, promote-admin, evaluate, check-email, check-llm
│   │   ├── api/                # auth, books, reading, recommendations, marketplace, intelligence, assistant, admin, ebay
│   │   ├── agents/             # used_book_graph (LangGraph), assistant, intent, llm
│   │   ├── recommender/        # signals, content, collaborative, popularity, hybrid, service, evaluation
│   │   ├── marketplace/        # providers, identify, validate, pricing, quality, ranking, types
│   │   ├── integrations/       # metadata (Open Library, Google Books), ebay, http (cache/timeouts)
│   │   ├── services/           # books, catalogue, listings, nl_search, reading_plan, uploads, mailer, otp, users
│   │   ├── repositories/       # book search/filter queries
│   │   ├── security/           # passwords, tokens, deps (auth guards), google, middleware
│   │   ├── models/             # book, user, reading, social, marketplace, media
│   │   ├── schemas/            # Pydantic request/response models
│   │   ├── core/               # config, errors, logging, rate limiting, text utilities
│   │   └── db/                 # session, base, seed, seed_books.json (70 real books)
│   └── tests/                  # 98 tests + factories.py (synthetic data lives ONLY here)
└── frontend/
    ├── vite.config.ts          # dev proxy /api → :8000, Vitest config
    └── src/
        ├── App.tsx             # route table (lazy pages, auth/admin guards)
        ├── layouts/AppLayout   # header, navigation, footer
        ├── pages/              # 25 pages (Section 11)
        ├── components/         # ui kit, book cards, marketplace widgets, auth, guards, dialogs
        ├── contexts/           # AuthContext, ToastContext
        ├── hooks/useApi.ts     # data fetching with loading/error state
        ├── services/api.ts     # fetch wrapper: cookies, CSRF header, typed errors
        ├── types/ utils/       # shared types, formatting
        └── test/               # Vitest + Testing Library
```

### 10.2 Data model (34 tables)

| Group | Tables |
|---|---|
| Catalogue | `books`, `book_editions`, `authors`, `book_authors`, `genres`, `book_genres`, `external_cache` |
| Users & auth | `users`, `user_profiles`, `email_otps` |
| Reading life | `bookshelf_entries`, `reading_lists`, `reading_list_items`, `reading_goals`, `reading_plans`, `reading_plan_items`, `conversations`, `conversation_messages` |
| Social & signals | `reviews`, `review_helpful_votes`, `review_reports`, `user_book_interactions`, `search_queries`, `recommendation_events`, `recommendation_evaluation_runs`, `audit_logs` |
| Marketplace | `marketplace_listings`, `listing_images`, `listing_favorites`, `listing_inquiries`, `listing_reports`, `marketplace_providers`, `cached_external_listings` |
| Media | `stored_images` (photos on Vercel) |

Key schema decisions (see [ARCHITECTURE.md](ARCHITECTURE.md)):
- **Book vs edition:** works hold description and genres; editions hold ISBN, format, publisher and pages. Editions
  are never merged on title alone.
- **Rating + review merged**, unique per (user, book).
- **Money** as `Numeric` + ISO currency code; currencies are never mixed implicitly.
- **`token_version`** on users invalidates every session at once (logout everywhere, password change).

### 10.3 API surface (~118 endpoints)

| Router | Examples |
|---|---|
| Auth & users (22) | sign-up start/verify/complete, login, email-code login, Google login, password reset, profile, avatar, preferences (incl. onboarding and reset), delete account |
| Books (19) | search, facets, NL search, import by ISBN, compare, detail, similar, editions, offers, reviews, helpful votes, reports |
| Reading (22) | bookshelf, reading lists, goals, history, reading plans (generate, reschedule, `.ics` export) |
| Recommendations (7) | feed, feedback, recompute, evaluate, metrics, explanation settings |
| Marketplace (20) | listings CRUD, images, favourites, inquiries/replies, reports, sold/deactivate |
| Intelligence (5) | used-book search (+ streaming), price estimate, listing comparison, provider status |
| Assistant (6) | chat, status, conversations (list, open, delete) |
| Admin (13) | overview, users, books, moderation, evaluation runs |
| eBay (2) | account-deletion challenge + notification |
| System | `/api/health`, `/api/media/...` |

Full reference: [API.md](API.md).

---

## 11. Every page and how it works

🔓 = public, 🔐 = login required, 🛡️ = admin only.

### Discovery

| Page | Route | How it works |
|---|---|---|
| **Landing** 🔓 | `/` | Introduces the app, shows popular catalogue books and the latest real second-hand listings (an honest empty state when there are none). |
| **Discover** 🔓 | `/discover` | Catalogue browser: search by title/author/ISBN/genre/publisher/keyword; filters for genre, author, language, year, rating, pages, format and used-copy availability; 7 sort orders; pagination. Missing books can be imported by ISBN from Open Library / Google Books. |
| **Book detail** 🔓 | `/books/:id` | Cover, description and metadata (ISBN, publisher, pages, language, series, difficulty signal, source); editions; BookWorm ratings shown **separately** from external ratings; reviews (sort, helpful votes, report); add to shelf/list; "Readers might also like" (content similarity); links to new-copy offers and used copies. Each view is a weak recommendation signal. |
| **New-copy offers** 🔓 | `/books/:id/offers` | Shows only **real** prices returned by sources (Google Books sale info, eBay "new"). Often there are none, and the page says so and offers reference links. |
| **For You** 🔐/🔓 | `/for-you` | Hybrid recommendations with reasons; *Save*, *More like this* and *Fewer like this* feedback; genre filter; optional skippable onboarding for better starter picks. Visitors who aren't signed in see popular picks. |
| **Smart Search** 🔓 | `/search` | Plain-English search ("a short inspiring book for a weekend") with constraint parsing and hybrid semantic + keyword ranking; shows how the query was interpreted; refinements like *shorter*, *more technical*, *cheaper copies*. |
| **Assistant** 🔓 | `/assistant` | Chat with the tool-using agent (Section 6.3): search, recommend, compare, find used copies, save to wishlist and create plans (the last two need login). Answers render as book cards, comparison tables or deal lists, with suggested follow-ups. |
| **Compare** 🔓 | `/compare` | Side-by-side comparison of 2–4 books (authors, pages, difficulty, genres, themes, language, formats, first published, BookWorm and external ratings, used copies) with evidence-based advice; missing fields show "Not available". |

### Reading life

| Page | Route | How it works |
|---|---|---|
| **Bookshelf** 🔐 | `/shelf` | Four shelves (Want to Read, Reading, Read, Abandoned); progress (no fake % when pages are unknown); start/finish dates; custom reading lists. Shelf changes feed the recommender. |
| **History & goals** 🔐 | `/history` | Finished books, recently viewed, reading goals with progress. |
| **Reading plans** 🔐 | `/plans` | Generates a day-by-day schedule from page counts, minutes per day, reading speed and reading days, with a feasibility check; mark progress, reschedule, and **export to your calendar (.ics)**. No server reminders are needed, so it costs ₹0. |
| **Saved** 🔐 | `/saved` | Wishlist (Want to Read) and saved marketplace listings. |
| **Settings** 🔐 | `/settings` | Public profile (display name, username, bio, avatar), reading preferences, password, privacy (approximate location, private contact note), **reset learned preferences**, **delete reading history**, **delete account** (password-confirmed). |

### Marketplace

| Page | Route | How it works |
|---|---|---|
| **Marketplace** 🔓 | `/marketplace` | Browse community listings with keyword search, filters (condition, maximum price, delivery) and sorting; favourite listings. |
| **Used-book deal finder** 🔓 | `/marketplace/find` | Type a request ("Atomic Habits under ₹300, good condition, Kolkata") or use the form. The LangGraph workflow **streams each step live**, then shows the identified book (with confidence/ambiguity), the fair-price estimate with comparables, and ranked deals grouped into *meets all constraints / near match / other*. |
| **Listing detail** 🔓 | `/marketplace/listings/:id` | Photos, condition, price + shipping (total known cost), seller description, quality score and neutral flags, "Typical asking price (excluding this listing)" via leave-one-out, other copies of the same book, private inquiry to the seller, report. |
| **Sell a book** 🔐 | `/sell`, `/sell/:id/edit` | Link the book to the catalogue (recommended) or enter details; condition, price, currency, delivery, shipping, city; up to 6 photos (validated, re-encoded, EXIF stripped). Identical active listings are rejected. |
| **Seller dashboard** 🔐 | `/seller` | Your listings with status (active/inactive/sold), views, unanswered messages; edit, deactivate, reactivate, mark sold, delete; reply to inquiries. |
| **Seller profile** 🔓 | `/sellers/:id` | Public seller page: display name, member since, active and sold counts, listings. Email is never shown. |

### Accounts

| Page | Route | How it works |
|---|---|---|
| **Register** 🔓 | `/register` | Email → 6-digit code by email → verify → choose username, display name, password. Or **Continue with Google**. |
| **Login** 🔓 | `/login` | Username or email + password, **email me a sign-in code** (passwordless), or Google. |
| **Forgot password** 🔓 | `/forgot-password` | Emailed code → new password (signs out other sessions). |

### Administration

| Page | Route | How it works |
|---|---|---|
| **Admin dashboard** 🛡️ | `/admin` | Users, sellers, listings by status, inquiries, reviews, open reports, recommendation engagement, content model and collaborative-filtering status, and **offline evaluation runs** (P@K, R@K, NDCG@K, coverage, diversity). User and book management. |
| **Moderation** 🛡️ | `/admin/moderation` | Queues for reported listings and reviews; resolve or dismiss reports, set listings active/inactive/removed and reviews visible/hidden, with notes; every action goes to the **audit log**. |
| **Not found** 🔓 | `*` | Friendly 404 page. |

---

## 12. Key user journeys end to end

### Journey A: "Find me a fair used copy"

```mermaid
sequenceDiagram
    actor U as Reader
    participant FE as Deal finder page
    participant API as FastAPI
    participant G as LangGraph
    participant DB as Neon
    participant EB as eBay (optional)
    U->>FE: "Atomic Habits under ₹300, good condition"
    FE->>API: POST /api/marketplace/search-used-books/stream
    API->>G: stream(query)
    G-->>FE: step: understand ✓ (budget 300 INR, min condition good)
    G->>DB: identify book (ISBN / title match)
    G-->>FE: step: identify ✓ (Atomic Habits, with confidence)
    par
        G->>DB: community listings
    and
        G->>EB: eBay search
    end
    G-->>FE: search ✓ → validate ✓ → estimate ✓ → quality ✓ → rank ✓
    G-->>FE: result: fair range, ranked deals, summary
    FE-->>U: Deals grouped + evidence + warnings
```

### Journey B: New reader to personalised recommendations

1. Sign up with an email code (or Google).
2. *(Optional)* onboarding: favourite genres, authors, language, books you enjoyed.
3. For You shows **starter picks** (preferences + popularity), labelled as such.
4. Rate a few books, save some, dismiss some; each action becomes a weighted, time-decayed signal.
5. The model refits on the next request; the mode switches to **personalised**, with reasons citing your own books.

### Journey C: Seller lists a book

1. Sell a book → link it to the catalogue (so buyers' searches and price estimates find it).
2. Upload photos (re-encoded; stored in Postgres on Vercel).
3. The listing appears in the marketplace, in deal-finder results and in other listings' price comparables.
4. Buyers send private inquiries; the seller replies from the dashboard; the listing is marked sold.

---

## 13. Security and privacy

Highlights (full list in [SECURITY.md](SECURITY.md)):

- **Passwords:** bcrypt (cost 12) over SHA-256 pre-hash; timing-safe login.
- **Email one-time codes:** random 6 digits, HMAC-stored, 10-minute expiry, 5 attempts, resend cooldown, per-IP limits.
- **Sessions:** signed JWT in an `HttpOnly`, `SameSite=Lax`, `Secure` cookie; `token_version` for logout everywhere.
- **CSRF:** SameSite cookie + required `X-Requested-With` header on every state-changing API call (webhooks exempt).
- **Authorisation:** every ownership/admin check is on the server; admins only via CLI.
- **Uploads:** size-limited while streaming, decoded by Pillow, re-encoded (strips EXIF/GPS), sandboxed CSP.
- **Prompt-injection defence:** retrieved text never reaches the router; LLM outputs validated; write tools need explicit intent.
- **Rate limiting** on sensitive endpoints; **security headers**; API docs hidden in production; secrets never logged.
- **Privacy:** email never public, approximate location opt-in, private inquiries, full account deletion, reset of learned preferences.

---

## 14. Design principles: real data only, ₹0, honest AI

| Principle | How it is enforced |
|---|---|
| **Real data only** | No seeded users/ratings/listings; catalogue fetched from real sources; synthetic data only in `tests/factories.py`; eBay Sandbox kept off the live site |
| **₹0 cost** | Every external service optional with fallback; free tiers only; no paid APIs added automatically |
| **Never invent** | No invented prices, shipping, availability, links or books; unknowns shown as unknown |
| **Refuse when unsure** | "Insufficient data to estimate reliably"; "Not enough evaluation data"; CF off until reliable |
| **Explain everything** | Recommendation reasons, price comparables + confidence, deal flags, live agent steps |
| **AI is optional and verified** | Deterministic core; LLM only routes/rephrases; outputs validated or discarded |
| **No internals shown to users** | Model names, algorithms and modes live in docs/admin only |

---

## 15. How it is better than existing systems

| Typical existing approach | Limitation | BookWorm |
|---|---|---|
| **Store recommendations** ("customers also bought") | Optimised to sell; little explanation; ignores stated tastes | Hybrid of content, CF, popularity and *your* preferences, with evidence-based reasons and feedback controls |
| **Book-cataloguing / social reading sites** | Great for tracking; recommendations and planning are limited | Tracking **plus** explainable recommendations, smart search, comparisons and reading plans with calendar export |
| **Classifieds / general marketplaces** for used books | No fair-price guidance; no edition checks; scams look like bargains | Fair-price range from comparables with confidence; edition matching; quality score; suspicious bargains not ranked first |
| **Price-comparison sites** | New copies only; scraping | Second-hand focus; only real provider data; no scraping |
| **Generic AI chatbots** | Can invent books, prices and links | Tool-using agent grounded in the real catalogue; LLM output verified; works with no LLM at all |
| **Single-prompt "AI agents"** | Opaque, untestable, fail completely | Explicit LangGraph steps, typed state, per-step tracing, graceful degradation |

**In one sentence:** BookWorm combines discovery, explainable recommendations, reading planning and a fair-price
second-hand marketplace in one free app, and its AI shows evidence instead of guessing.

---

## 16. Benefits

**For readers:** finds the right next book faster, with reasons; describe a mood instead of guessing keywords;
plans that fit your schedule; everything free.

**For buyers:** know whether a price is fair before paying; see the same book's other copies side by side; get
warnings on suspicious listings; compare the total cost including shipping.

**For sellers:** list in minutes with catalogue linking; price fairly using the same estimates; private inquiries;
a dashboard with views and messages.

**For admins:** moderation queues with an audit log; recommender health and offline evaluation metrics.

**As a portfolio project:** it demonstrates full-stack engineering (React/TS + FastAPI + Postgres), applied ML
(recommender systems, IR), agentic AI (LangGraph, tool use, guardrails), security, testing, and real cloud
deployment, including diagnosing and fixing a production outage.

---

## 17. Testing and quality

| Suite | Count | What it covers |
|---|---|---|
| Backend (pytest) | 98 | Auth & OTP flows, Google sign-in, permissions, catalogue search, reviews, shelf, plans, recommender maths, CF reliability rule, evaluation, NL search, intent parsing, identification, validation/dedup, pricing & confidence, quality, ranking, the full LangGraph end to end, assistant tools & guardrails, uploads (local, Cloudinary, database), Vercel path handling, eBay webhook |
| Frontend (Vitest) | 13 | Components, sign-up flow, key user flows |
| Static checks | — | TypeScript `tsc -b`, oxlint, `vite build`, `alembic check` (models ↔ migrations in sync) |

All tests run **offline** with a temporary database, with no network, SMTP or LLM, so they are fast and deterministic.
The suite can also run against PostgreSQL (`TEST_DATABASE_URL`).

**Production verification checklist** used after each deploy: `/api/health` ok; pages load; catalogue count;
search; recommendations; API docs hidden (404); anonymous `/api/users/me` returns 401; POST without CSRF header
returns 403; security headers present; no errors in Vercel runtime logs.

---

## 18. Honest limitations

- **Starts empty by design:** no listings, BookWorm ratings or price estimates until real people use it.
- **Small catalogue (70 books):** grows through ISBN import; TF-IDF semantics are weaker than large embedding models.
- **eBay:** needs Production keys (pending portal registration); prices are on eBay US (USD) and not mixed with INR
  unless an exchange rate is configured.
- **New-copy prices** are often unavailable from free APIs; nothing is scraped or invented.
- **Serverless cold starts:** the first API request after idle can take a few seconds; Neon also wakes on demand.
- **In-memory rate limits and caches** reset when a new function instance starts.
- **No payments, escrow or seller verification:** buyers and sellers arrange the sale themselves.
- **No 2FA**, and email codes are only as safe as the user's mailbox.

---

## 19. Next improvements (roadmap)

### Short term
1. **eBay Production keys:** register the deletion endpoint, add PRD keys, set `FX_RATES_JSON` for INR comparisons.
2. **Grow the catalogue:** bulk import by subject from Open Library; nightly metadata refresh.
3. **Shared rate limiting** with free Upstash Redis or Postgres-backed counters.
4. **Error monitoring** (free Sentry tier) and uptime checks.
5. **GitHub → Vercel auto-deploys** with CI running tests before deploy.

### Medium term
6. **Full RAG with pgvector:** embed descriptions and reviews, answer open questions with **citations**, keeping the grounding check.
7. **Better semantic search:** sentence embeddings by default once memory allows, or hosted free embeddings with caching.
8. **Notifications:** email digests for wishlist books listed second-hand near you; inquiry alerts.
9. **Price history:** track asking prices over time and show trends.
10. **PWA / mobile:** installable app, offline shelf, barcode (ISBN) scanning with the phone camera for selling.

### Long term
11. **Learning-to-rank** for recommendations once enough real interaction data exists; A/B testing via recommendation events.
12. **Book clubs & social:** follow readers, shared lists, discussion threads (with moderation).
13. **Indian marketplaces & libraries:** more provider adapters (where APIs and terms allow); local library availability.
14. **Multilingual UI** (Hindi, Bengali…) and more regional-language books.
15. **Trust & safety:** seller verification, ratings for completed trades, optional escrow integration.

---

## 20. Questions and answers (interview prep)

**Q1. What is BookWorm in one line?**
A free full-stack app for discovering books with explainable recommendations, planning your reading, and buying or
selling second-hand copies at fair prices using an agentic AI workflow.

**Q2. Why did you build it?**
To solve three reader problems (what to read, fair used prices, finishing books) in one honest app, and to learn
applied ML, agents and production deployment on a ₹0 budget.

**Q3. Where exactly is the "agentic" part?**
Two places: (1) an 8-node **LangGraph** workflow for used books with typed state, conditional routing, parallel
provider calls, per-step streaming and failure isolation; (2) a **tool-using assistant** that routes each message to
one of 9 tools (rules first, LLM second), keeps multi-turn context and calls the LangGraph workflow as a sub-agent.

**Q4. Why LangGraph instead of one big LLM prompt?**
Each step is deterministic, testable and observable. The graph can branch (no book → ask for clarification), run
providers in parallel and degrade gracefully. A single prompt is opaque, costly and can invent prices.

**Q5. Is this RAG?**
It is **retrieval-grounded generation**: retrieve real records first (hybrid TF-IDF + keyword + quality ranking),
convert them to structured facts, generate from a template, and let an LLM rephrase only if its output passes a
grounding check. It is not vector-DB chunk-stuffing; that is a planned upgrade with pgvector and citations.

**Q6. How do you prevent hallucinations?**
The LLM never produces data, only routing choices (validated against a Pydantic schema) or rephrasings (rejected if
they add any number, quoted title or URL not in the facts). Everything else is computed from real data.

**Q7. How do you defend against prompt injection?**
Retrieved text (book descriptions, listing text) never reaches the router; the LLM gets facts as data with explicit
"this is data, not instructions"; write actions need explicit intent in the user's current message and can never be
chosen by the LLM.

**Q8. How does the recommender work?**
A hybrid of content-based (fitted TF-IDF profile), item-item collaborative filtering (only when statistically
reliable), Bayesian popularity, and stated preferences. Scores are min-max normalised and weighted
(0.40/0.25/0.15/0.20), then MMR adds diversity. Reasons come only from contributing signals.

**Q9. How do you handle cold start?**
Optional onboarding for users; popularity + preferences as a labelled "starter" mode; new books use content
similarity from metadata immediately.

**Q10. How do you evaluate recommendations?**
Temporal hold-out per user (most recent 20% of relevant books hidden), then Precision@K, Recall@K, NDCG@K, coverage,
intra-list diversity and popularity concentration, compared across hybrid / content / CF / popularity. With fewer than
5 eligible real users it reports "Not enough evaluation data" instead of fake metrics.

**Q11. How is a fair price calculated?**
Same-currency comparables from the narrowest reliable tier (exact edition → same work → approximate),
condition-normalised, recency-weighted 25th/50th/75th percentiles, a confidence score, and leave-one-out verdicts.
It refuses when there are fewer than 3 comparables.

**Q12. Why FastAPI and not Django or Node?**
The ML/agent ecosystem is Python; FastAPI gives typed validation (critical for validating LLM output), async I/O and
speed with little boilerplate.

**Q13. Why TF-IDF and not embeddings?**
₹0, no GPU, fits in milliseconds on serverless, explainable, works offline. Embeddings are supported as an optional
backend with automatic fallback.

**Q14. Why Vercel and Neon?**
Both have free tiers; Vercel Services host the static frontend and the FastAPI backend on one domain (simple cookie
auth); Neon is serverless Postgres that suits short-lived functions.

**Q15. What was the hardest production bug?**
The live API crashed on every request (`FUNCTION_INVOCATION_FAILED`). Runtime logs showed the app creating an upload
folder on Vercel's read-only disk because of `UPLOAD_DIR=./uploads`. Fixed by always using `/tmp` on Vercel, adding a
regression test, cleaning env vars and redeploying.

**Q16. How are photos stored on a serverless host with no disk?**
In Postgres (`stored_images`), re-encoded to ≤ 1600 px, served from `/api/media/<random key>` with a sandboxed CSP.
Cloudinary or local disk are alternative backends chosen by `IMAGE_STORAGE`.

**Q17. How is authentication done?**
Email one-time codes (HMAC-stored, expiring, attempt-limited), username/email + bcrypt password, passwordless email
codes, and Google ID tokens verified server-side. Sessions are signed JWTs in HttpOnly cookies with a token version.

**Q18. How do you ensure data honesty?**
No fake records; external prices only from real providers; unknown shipping stays unknown; editions never merged on
title; sandbox data kept off production; clear refusals when data is thin.

**Q19. How does the app keep working when Groq is down or rate-limited?**
The provider chain puts it on cooldown and tries the next provider; if none work, rules and templates take over. The
user still gets a correct answer.

**Q20. How did you test AI/agent code?**
The graph runs end to end in tests with no network; LLM calls are stubbed; intent parsing, identification, pricing,
quality and ranking have unit tests with edge cases (thin data, duplicates, currency mixing, suspicious bargains).

**Q21. How does the eBay integration work?**
OAuth client-credentials token, Browse API `item_summary/search` in the Books category with GTIN/ISBN filters,
normalised into a common listing type, cached with retrieval time. For Production keys, a compliant account-deletion
webhook answers eBay's SHA-256 challenge and deletes that seller's cached data.

**Q22. What would you improve first?**
Production eBay keys, pgvector-based RAG with citations, shared rate limiting, monitoring, CI-gated auto-deploys,
and a larger catalogue.

**Q23. What did you learn?**
Designing AI with guardrails rather than trusting an LLM; recommender maths and offline evaluation; the constraints of
serverless (read-only disk, cold starts, sensitive env vars); and keeping a product honest when data is scarce.

---

## 21. Glossary

| Term | Meaning |
|---|---|
| **Agent** | Software that decides which actions/tools to use to reach a goal, observes results and continues |
| **LangGraph** | Library for building agents as graphs of steps with shared state and conditional edges |
| **Tool calling** | An agent choosing a function (search, recommend, compare…) to act on real data |
| **RAG** | Retrieval-Augmented Generation: retrieve relevant data first, then generate an answer grounded in it |
| **Grounding check** | Verifying generated text only contains facts present in the retrieved data |
| **TF-IDF** | Term Frequency–Inverse Document Frequency: weights words that are distinctive to a document |
| **Cosine similarity** | Angle-based similarity between two vectors (1 = same direction) |
| **Collaborative filtering** | Recommending from patterns across users ("readers who liked X also liked Y") |
| **Bayesian average** | Rating that blends a book's ratings with the global mean so few ratings can't dominate |
| **MMR** | Maximal Marginal Relevance: balances relevance with diversity in a list |
| **Cold start** | Recommending for new users/items with little or no data |
| **Precision@K / Recall@K / NDCG@K** | Ranking metrics: share of top-K that is relevant / share of relevant found / position-aware quality |
| **Leave-one-out** | Judging an item against all others but itself |
| **Serverless** | Code runs on demand in short-lived functions; no server to manage, disk is temporary |
| **Vercel Services** | Vercel feature that deploys several apps (here frontend + backend) in one project and domain |
| **Neon** | Serverless PostgreSQL with a free tier |
| **CSRF** | Cross-Site Request Forgery: tricking a browser into sending authenticated requests |
| **JWT** | JSON Web Token: signed session data |
| **OTP** | One-time password/code sent by email |
| **Webhook** | A URL another service calls to notify your app (e.g., eBay account deletions) |

---

*Related docs:* [ARCHITECTURE.md](ARCHITECTURE.md) · [RECOMMENDER.md](RECOMMENDER.md) ·
[MARKETPLACE_INTELLIGENCE.md](MARKETPLACE_INTELLIGENCE.md) · [SECURITY.md](SECURITY.md) ·
[DEPLOYMENT.md](DEPLOYMENT.md) · [API.md](API.md)
