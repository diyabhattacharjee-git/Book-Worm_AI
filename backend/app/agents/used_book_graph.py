"""Second-hand book workflow: a hybrid of LLM-powered agents and deterministic components (LangGraph).

    understand ─┬─> identify ─> search ─> validate ─> estimate ─> quality ─> rank ─> recommend
                ├────────────────^ (browse: no particular book, so nothing to identify)
                └─> recommend (a price question that names no book: ask which one)
    search / validate jump to `recommend` when nothing is found.

LLM-powered agents, which reason with a model only when their deterministic first pass isn't enough:
  understand  Intent Understanding Agent       (app.agents.intent)
  identify    Book Identification Agent        (app.agents.marketplace_agents)
  search      Local Marketplace Search Agent   (app.agents.marketplace_agents)
  recommend   Recommendation Agent             (app.agents.marketplace_agents)
Deterministic Python components, with no model involved:
  validate    Listing Validation   (app.marketplace.validate)
  estimate    Price Estimation     (app.marketplace.pricing)
  quality     Quality Assessment   (app.marketplace.quality)
  rank        Deal Ranking         (app.marketplace.ranking)

Every node reads and writes the shared `UsedBookState`. Model calls are limited by `llm_budget`: each
agent that calls a model takes one from it, so a run never makes more calls than its caller allowed.
Every model output is validated with a schema; on any failure the agent keeps its deterministic result.
Retrieved listing text is cleaned before a model sees it and is never treated as instructions.
"""

from __future__ import annotations

import json
import logging
import operator
import time
from collections.abc import Callable, Iterator
from datetime import datetime, timezone
from typing import Annotated, Any, TypedDict

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph

from app.agents import llm
from app.agents import marketplace_agents as agents
from app.agents.intent import SearchParams, llm_understand, parse_rules, rules_are_unsure
from app.core.logging import log_event
from app.db.session import SessionLocal
from app.marketplace.identify import IdentifiedBook
from app.marketplace.pricing import PriceEstimate, estimate_price, interpret_price
from app.marketplace.providers import search_all
from app.marketplace.quality import QualityReport, assess
from app.marketplace.ranking import Constraints, rank, verdicts_for
from app.marketplace.types import NormalizedListing
from app.marketplace.validate import browse_group, validate_and_dedupe

logger = logging.getLogger("bookworm.agents.used_book")

STEPS = [
    ("understand", "Understanding your request"),
    ("identify", "Identifying the book"),
    ("search", "Searching BookWorm listings"),
    ("validate", "Validating listings"),
    ("estimate", "Estimating fair prices"),
    ("quality", "Checking listing quality"),
    ("rank", "Ranking deals"),
    ("recommend", "Preparing recommendations"),
]
STEP_LABELS = dict(STEPS)
# Which nodes are LLM-powered agents and which are deterministic components (reported in the trace).
KIND = {"understand": "agent", "identify": "agent", "search": "agent", "recommend": "agent",
        "validate": "component", "estimate": "component", "quality": "component", "rank": "component"}
DEFAULT_LLM_BUDGET = 3

DISCLAIMERS = [
    "Prices shown are sellers' asking prices, not completed sale prices.",
    "BookWorm doesn't process payments or guarantee transactions; inspect the book before paying.",
]


class UsedBookState(TypedDict, total=False):
    query: str | None
    form: dict
    allow_network: bool
    use_llm: bool
    llm_budget: int
    user_id: int | None
    mode: str  # specific | browse
    params: dict
    book: dict | None
    search_plan: list[str]
    provider_results: list[dict]
    raw_listings: list[dict]
    listings: list[dict]
    excluded: list[dict]
    groups: dict[str, str]  # browse: listing uid -> the book it is a copy of
    estimate: dict | None
    estimates: dict[str, dict]  # browse: group -> that book's estimate
    verdicts: dict
    quality: dict
    ranking: list[dict]
    recommendations: list[dict]
    status: str
    response: dict
    errors: Annotated[list[str], operator.add]
    trace: Annotated[list[dict], operator.add]


def _emit(event: dict) -> None:
    try:
        get_stream_writer()(event)
    except Exception:  # not running in stream mode
        pass


def _llm_ok(state: UsedBookState) -> bool:
    return (state.get("allow_network", True) and state.get("use_llm", True) and state.get("llm_budget", 0) > 0
            and llm.is_available())


def _spend(state: UsedBookState, spent: bool) -> dict:
    return {"llm_budget": state.get("llm_budget", 0) - 1} if spent else {}


def step(name: str) -> Callable:
    """Wrap a node: emit 'running', time it, isolate failures into `errors`."""

    def deco(fn: Callable[[UsedBookState], dict]) -> Callable[[UsedBookState], dict]:
        def wrapper(state: UsedBookState) -> dict:
            _emit({"type": "step", "step": name, "label": STEP_LABELS[name], "status": "running"})
            started = time.perf_counter()
            try:
                update = fn(state) or {}
                status, err = "completed", None
            except Exception as exc:  # a failing node degrades the result, never crashes the workflow
                logger.exception("node failed", extra={"data": {"node": name}})
                update, status, err = {}, "failed", f"{STEP_LABELS[name]} failed ({type(exc).__name__})"
            ms = int((time.perf_counter() - started) * 1000)
            entry = {"step": name, "label": STEP_LABELS[name], "status": status, "duration_ms": ms, "kind": KIND[name],
                     "summary": update.pop("_summary", None), "method": update.pop("_method", "deterministic")}
            log_event(logger, "node finished", node=name, kind=KIND[name], status=status, duration_ms=ms,
                      method=entry["method"])
            update.setdefault("trace", [])
            update["trace"] = update["trace"] + [entry]
            if err:
                update["errors"] = update.get("errors", []) + [err]
            return update

        wrapper.__name__ = fn.__name__
        return wrapper

    return deco


# ------------------------------------------------------------- agent nodes
@step("understand")
def understand(state: UsedBookState) -> dict:
    """Intent Understanding Agent."""
    form = {k: v for k, v in (state.get("form") or {}).items() if v not in (None, "", "any")}
    query = (state.get("query") or "").strip()
    method, spent = "rules", False
    with SessionLocal() as db:
        params = parse_rules(db, query) if query else SearchParams()
    if query and _llm_ok(state) and rules_are_unsure(params) and not (form.get("title") or form.get("isbn")):
        spent = True
        try:
            params, method = llm_understand(query, params)
        except llm.LLMUnavailable as exc:
            logger.info("intent agent fell back to rules", extra={"data": {"reason": str(exc)}})
    data = params.model_dump()
    for k in ("title", "author", "isbn", "edition", "max_price", "min_condition", "location"):
        if form.get(k):
            data[k] = form[k]
    if form.get("title"):
        data["title_source"] = "form"
    if form.get("currency"):
        data["currency"] = form["currency"]
    if form.get("delivery"):
        data["delivery"] = form["delivery"]
    params = SearchParams(**{k: v for k, v in data.items() if k in SearchParams.model_fields})
    if (params.title or params.isbn) and params.intent == "browse_listings":
        params.intent = "used_book_search"
    if params.title or params.isbn:
        params.needs_clarification, params.clarification = False, None
    mode = "browse" if params.intent == "browse_listings" else "specific"
    bits = [f"book: {params.title or params.isbn}"] if (params.title or params.isbn) else []
    if mode == "browse":
        bits.append("show what's available" + (f" by {params.author}" if params.author else ""))
    if params.max_price:
        bits.append(f"budget {params.currency} {params.max_price:g}")
    if params.min_condition:
        bits.append(f"condition {params.min_condition.replace('_', ' ')} or better")
    if params.location:
        bits.append(f"location {params.location}")
    return {"params": params.model_dump(), "mode": mode,
            "status": "needs_clarification" if params.needs_clarification else "running",
            "_summary": ", ".join(bits) or "Couldn't find a book in the request",
            "_method": method if spent else params.extraction_method, **_spend(state, spent)}


@step("identify")
def identify_book(state: UsedBookState) -> dict:
    """Book Identification Agent."""
    p = state["params"]
    llm_ok = _llm_ok(state)
    with SessionLocal() as db:
        ib, method, spent = agents.identify_book(db, isbn=p.get("isbn"), title=p.get("title"), author=p.get("author"),
                                                 allow_network=state.get("allow_network", True), llm_ok=llm_ok)
    summary = (f"{ib.title} (confidence {ib.confidence:.2f})" if ib.found
               else "Not identified; matching listings by their title")
    if ib.ambiguous:
        summary += ", several books share this title"
    return {"book": ib.to_dict(), "_summary": summary, "_method": method, **_spend(state, spent)}


def _search(req) -> tuple[list[dict], list[dict]]:
    results = search_all(req)
    raw = [it.model_dump(mode="json") for r in results for it in r.listings]
    summaries = [{"provider": r.provider, "label": r.label, "ok": r.ok, "count": len(r.listings), "error": r.error,
                  "skipped": r.skipped, "duration_ms": r.duration_ms,
                  "fetched_at": r.fetched_at.isoformat() if r.fetched_at else None} for r in results]
    return raw, summaries


@step("search")
def search_marketplace(state: UsedBookState) -> dict:
    """Local Marketplace Search Agent: plans and runs the searches of BookWorm's own listings."""
    browse = state.get("mode") == "browse"
    req = agents.plan_search(state["params"], state.get("book"), browse)
    plan = agents.describe_plan(req)
    raw, summaries = _search(req)
    method, spent = "deterministic plan", False
    if not raw and not browse and req.title and _llm_ok(state) and all(s["ok"] for s in summaries):
        spent = True
        try:
            titles, provider = agents.replan_titles(state["params"], state.get("book"), req)
        except llm.LLMUnavailable as exc:
            titles = []
            logger.info("search agent could not re-plan", extra={"data": {"reason": str(exc)}})
        else:
            method = f"deterministic plan + re-plan by llm:{provider}"
        if titles:
            req.extra_titles = [*req.extra_titles, *titles]
            plan.append("other spellings " + " / ".join(f"“{t}”" for t in titles))
            raw, summaries = _search(req)
    count = sum(s["count"] for s in summaries if s["ok"])
    errors = [f"{s['label']}: {s['error']}" for s in summaries if s["error"]]
    text = f"Searched {', '.join(plan)}: {count} listing(s)" if not errors else "; ".join(errors)
    return {"provider_results": summaries, "raw_listings": raw, "errors": errors, "search_plan": plan,
            "_summary": text, "_method": method, "status": "running" if raw else "no_results", **_spend(state, spent)}


# ------------------------------------------------------- component nodes
@step("validate")
def validate(state: UsedBookState) -> dict:
    """Listing Validation (deterministic)."""
    items = [NormalizedListing(**d) for d in state.get("raw_listings", [])]
    book = IdentifiedBook(**state["book"]) if state.get("mode") != "browse" and state.get("book") else None
    if state.get("mode") != "browse" and book is None:
        book = IdentifiedBook(found=False, confidence=0.0, method="no_input", title=state["params"].get("title"))
    kept, excluded = validate_and_dedupe(items, book)
    groups = {k.uid: browse_group(k) for k in kept} if state.get("mode") == "browse" else {}
    return {"listings": [k.model_dump(mode="json") for k in kept], "excluded": excluded, "groups": groups,
            "status": "running" if kept else "no_results",
            "_summary": f"{len(kept)} relevant listing(s), {len(excluded)} excluded"}


@step("estimate")
def estimate(state: UsedBookState) -> dict:
    """Price Estimation (deterministic)."""
    p = state["params"]
    items = [NormalizedListing(**d) for d in state["listings"]]
    cur = p.get("currency", "INR")
    target_cond = p.get("min_condition") or "good"

    def leave_one_out(pool: list[NormalizedListing]) -> Callable[[NormalizedListing], PriceEstimate]:
        return lambda it: estimate_price(pool, cur, it.condition if it.condition != "unknown" else "good", exclude_uid=it.uid)

    if state.get("mode") == "browse":
        by_group: dict[str, list[NormalizedListing]] = {}
        for it in items:
            by_group.setdefault(state["groups"][it.uid], []).append(it)
        estimates = {g: estimate_price(pool, cur, target_cond).to_dict() for g, pool in by_group.items()}
        verdicts: dict[str, dict] = {}
        for pool in by_group.values():
            verdicts.update(verdicts_for(pool, leave_one_out(pool)))
        priced = sum(1 for e in estimates.values() if e["status"] == "ok")
        return {"estimate": None, "estimates": estimates, "verdicts": verdicts,
                "_summary": f"{len(by_group)} book(s); enough comparable listings to price {priced} of them"}
    est = estimate_price(items, cur, target_cond)
    verdicts = verdicts_for(items, leave_one_out(items))
    if p.get("asking_price"):
        verdicts["__asking__"] = {**interpret_price(p["asking_price"], est), "price": p["asking_price"]}
    summary = (f"{cur} {est.low:g}-{est.high:g} ({est.confidence} confidence, {est.n_comparables} comparables)"
               if est.status in ("ok", "rule_based") else "Not enough comparable listings to estimate reliably")
    return {"estimate": est.to_dict(), "verdicts": verdicts, "_summary": summary}


def _estimate_for(state: UsedBookState, uid: str) -> PriceEstimate | None:
    if state.get("mode") == "browse":
        e = (state.get("estimates") or {}).get(state["groups"][uid])
        return PriceEstimate(**e) if e else None
    return PriceEstimate(**state["estimate"]) if state.get("estimate") else None


@step("quality")
def quality(state: UsedBookState) -> dict:
    """Quality Assessment (deterministic)."""
    reports = {}
    for d in state["listings"]:
        it = NormalizedListing(**d)
        reports[it.uid] = assess(it, _estimate_for(state, it.uid)).to_dict()
    flagged = sum(1 for r in reports.values() if r["flags"])
    return {"quality": reports, "_summary": f"{len(reports)} scored, {flagged} with cautions"}


@step("rank")
def rank_deals(state: UsedBookState) -> dict:
    """Deal Ranking (deterministic)."""
    p = state["params"]
    items = [NormalizedListing(**d) for d in state["listings"]]
    q = {uid: QualityReport(**r) for uid, r in state["quality"].items()}
    c = Constraints(max_price=p.get("max_price"), currency=p.get("currency", "INR"), min_condition=p.get("min_condition"),
                    location=p.get("location"), delivery=p.get("delivery", "any"))
    if state.get("mode") == "browse":
        estimates = {g: PriceEstimate(**e) for g, e in (state.get("estimates") or {}).items()}
        ranked = rank(items, q, None, state.get("verdicts", {}), c, groups=state["groups"], estimates=estimates)
    else:
        est = PriceEstimate(**state["estimate"]) if state.get("estimate") else None
        ranked = rank(items, q, est, state.get("verdicts", {}), c)
    matches = sum(1 for r in ranked if r.group == "match")
    return {"ranking": [r.to_dict() for r in ranked],
            "_summary": f"{matches} match all your constraints, {len(ranked) - matches} other option(s)"}


# ------------------------------------------------------- recommendation
def _money(cur: str | None, v: float | None) -> str:
    return f"{cur or ''} {v:,.0f}".strip() if v is not None else "an unknown price"


def _deterministic_summary(state: UsedBookState, picks: list[dict] | None = None) -> str:
    p, b = state.get("params", {}), state.get("book") or {}
    if state.get("status") == "needs_clarification":
        return p.get("clarification") or "Please tell me which book you're looking for."
    ranking = state.get("ranking", [])
    listings = {d["uid"]: d for d in state.get("listings", [])}
    est = state.get("estimate") or {}
    searched = ", ".join(r["label"] for r in state.get("provider_results", []) if r["ok"]) or "no sources"
    if state.get("mode") == "browse":
        scope = f" by {p['author']}" if p.get("author") else ""
        if not ranking:
            return (f"There are no second-hand listings{scope} available on BookWorm right now. "
                    "New copies are listed often, so please check again soon.")
        matches = [r for r in ranking if r["group"] == "match"]
        constrained = any(p.get(k) for k in ("max_price", "min_condition", "location")) or p.get("delivery") not in (None, "any")
        parts = [f"There {'is' if len(ranking) == 1 else 'are'} {len(ranking)} second-hand listing(s){scope} on BookWorm "
                 "right now" + (f"; {len(matches)} meet all your preferences." if constrained else ".")]
        top = (picks or [{}])[0].get("uid") or (matches or ranking)[0]["uid"]
        d = listings[top]
        parts.append(f"Top pick: “{d['title']}” ({d['condition'].replace('_', ' ')}) at {_money(d.get('currency'), d.get('price'))}.")
        personal = [x for x in (picks or []) if x.get("personal")]
        if personal:
            parts.append(f"“{listings[personal[0]['uid']]['title']}” is a personal match: {personal[0]['why'].lower()}.")
        return " ".join(parts)
    title = b.get("title") or p.get("title") or p.get("isbn") or "this book"
    if not ranking:
        parts = [f"No available second-hand listings for “{title}” were found ({searched} searched)."]
        if state.get("excluded"):
            parts.append(f"{len(state['excluded'])} result(s) were excluded as inactive or not the same book.")
        return " ".join(parts)
    matches = [r for r in ranking if r["group"] == "match"]
    best = (matches or ranking)[0]
    bl = listings[best["uid"]]
    parts = [f"Found {len(ranking)} relevant listing(s) for “{title}”; {len(matches)} meet all your constraints."]
    lead = "Best match" if matches else "Closest option (doesn't meet every constraint)"
    parts.append(f"{lead}: a {bl['condition'].replace('_', ' ')} copy from {bl['provider_label']} at "
                 f"{_money(bl.get('currency'), bl.get('price'))}" + (f" ({best['reasons'][0]})." if best["reasons"] else "."))
    if est.get("status") in ("ok", "rule_based"):
        parts.append(f"Typical asking range for a {est['condition'].replace('_', ' ')} copy: "
                     f"{est['currency']} {est['low']:,.0f}-{est['high']:,.0f} ({est['confidence']} confidence, "
                     f"{est['n_comparables']} comparable listing(s)).")
    else:
        parts.append("There aren't enough comparable listings to estimate a fair price reliably.")
    asking = (state.get("verdicts") or {}).get("__asking__")
    if asking:
        parts.append(f"Your quoted price of {p.get('currency')} {asking['price']:,.0f}: {asking['text']}")
    return " ".join(parts)


@step("recommend")
def recommend(state: UsedBookState) -> dict:
    """Recommendation Agent: interprets the ranked results for this reader."""
    listings = {d["uid"]: d for d in state.get("listings", [])}
    for d in listings.values():
        d["total_known_cost"] = (d["price"] + (d.get("shipping_cost") or 0.0)) if d.get("price") is not None else None
        d["total_cost_complete"] = d.get("price") is not None and d.get("shipping_known", False)
    ranking = state.get("ranking", [])
    with SessionLocal() as db:
        prof = agents.reader_profile(db, state.get("user_id")) if ranking else agents.ReaderProfile()
    picks = agents.rule_picks(ranking, listings, prof) if ranking else []
    fallback = _deterministic_summary(state, picks)
    text, source, spent = fallback, "deterministic", False
    if ranking and _llm_ok(state):
        spent = True
        try:
            text, llm_picks, provider = agents.llm_recommend(agents.recommendation_facts(state, prof, fallback))
        except llm.LLMUnavailable:
            text = fallback
        except ValueError as exc:
            logger.info("recommendation rejected", extra={"data": {"reason": str(exc)}})
            text, source = fallback, "deterministic (LLM output rejected by validation)"
        else:
            source = f"llm:{provider} (validated against results)"
            picks = llm_picks or picks
    by_uid = {x["uid"]: x for x in picks}
    deals = []
    for r in ranking:
        d = listings[r["uid"]]
        deals.append({"listing": d, "deal": r, "quality": (state.get("quality") or {}).get(r["uid"]),
                      "recommendation": by_uid.get(r["uid"])})
    status = state.get("status") if state.get("status") in ("needs_clarification", "no_results") else "ok"
    response = {
        "status": status,
        "mode": state.get("mode", "specific"),
        "summary": {"text": text, "source": source, "deterministic_text": fallback},
        "params": state.get("params"),
        "book": state.get("book") if state.get("mode") != "browse" else None,
        "providers": state.get("provider_results", []),
        "search_plan": state.get("search_plan", []),
        "estimate": state.get("estimate"),
        "asking_price_verdict": (state.get("verdicts") or {}).get("__asking__"),
        "recommendations": picks,
        "deals": deals,
        "excluded": state.get("excluded", []),
        "errors": state.get("errors", []),
        "disclaimers": DISCLAIMERS,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
    return {"response": response, "recommendations": picks, "_summary": "Results ready", "_method": source,
            **_spend(state, spent)}


# ----------------------------------------------------------------- routing
def after_understand(state: UsedBookState) -> str:
    if state.get("status") == "needs_clarification":
        return "recommend"
    return "search" if state.get("mode") == "browse" else "identify"


def after_search(state: UsedBookState) -> str:
    return "recommend" if state.get("status") == "no_results" else "validate"


def after_validate(state: UsedBookState) -> str:
    return "recommend" if state.get("status") == "no_results" else "estimate"


def build_graph():
    g = StateGraph(UsedBookState)
    for name, fn in (("understand", understand), ("identify", identify_book), ("search", search_marketplace),
                     ("validate", validate), ("estimate", estimate), ("quality", quality), ("rank", rank_deals),
                     ("recommend", recommend)):
        g.add_node(name, fn)
    g.add_edge(START, "understand")
    g.add_conditional_edges("understand", after_understand,
                            {"identify": "identify", "search": "search", "recommend": "recommend"})
    g.add_edge("identify", "search")
    g.add_conditional_edges("search", after_search, {"validate": "validate", "recommend": "recommend"})
    g.add_conditional_edges("validate", after_validate, {"estimate": "estimate", "recommend": "recommend"})
    g.add_edge("estimate", "quality")
    g.add_edge("quality", "rank")
    g.add_edge("rank", "recommend")
    g.add_edge("recommend", END)
    return g.compile()


GRAPH = build_graph()


def initial_state(query: str | None, form: dict | None, allow_network: bool = True, use_llm: bool = True,
                  user_id: int | None = None, llm_budget: int = DEFAULT_LLM_BUDGET) -> UsedBookState:
    return {"query": query, "form": form or {}, "allow_network": allow_network, "use_llm": use_llm,
            "llm_budget": max(0, llm_budget) if use_llm else 0, "user_id": user_id, "errors": [], "trace": []}


def run(query: str | None, form: dict | None = None, allow_network: bool = True, use_llm: bool = True,
        user_id: int | None = None, llm_budget: int = DEFAULT_LLM_BUDGET) -> dict:
    final = GRAPH.invoke(initial_state(query, form, allow_network, use_llm, user_id, llm_budget))
    resp = final.get("response") or {"status": "error", "errors": final.get("errors", [])}
    resp["trace"] = final.get("trace", [])
    return resp


def stream(query: str | None, form: dict | None = None, allow_network: bool = True, user_id: int | None = None,
           llm_budget: int = DEFAULT_LLM_BUDGET) -> Iterator[str]:
    """NDJSON events: step running/completed as they actually happen, then the result."""
    trace: list[dict] = []
    final_response: dict[str, Any] | None = None
    try:
        for mode, chunk in GRAPH.stream(initial_state(query, form, allow_network, True, user_id, llm_budget),
                                        stream_mode=["custom", "updates"]):
            if mode == "custom":
                yield json.dumps(chunk) + "\n"
                continue
            for _node, update in chunk.items():
                for entry in (update or {}).get("trace", []):
                    trace.append(entry)
                    yield json.dumps({"type": "step", **entry}) + "\n"
                if update and update.get("response"):
                    final_response = update["response"]
    except Exception:
        logger.exception("workflow crashed")
        yield json.dumps({"type": "error", "detail": "The search workflow failed unexpectedly."}) + "\n"
        return
    if final_response is not None:
        final_response["trace"] = trace
        yield json.dumps({"type": "result", "data": final_response}, default=str) + "\n"
