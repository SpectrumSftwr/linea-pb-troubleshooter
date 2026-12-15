import logging
import uuid

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from src.agents.answer import AnswerUnavailable, generate_answer
from src.agents.feedback import log_answer, log_rating
from src.agents.grounding import check_grounding
from src.agents.providers import model_name
from src.config import settings
from src.retrieval.search import SearchResult, VersionRequiredError, search
from src.validation.models import QueryDraft, QueryRejected
from src.validation.pipeline import TEXT_VALIDATORS, validate_query

logger = logging.getLogger(__name__)

app = FastAPI(title=settings.app_name)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Hard caps checked by pydantic (422) before any validation rule runs
MAX_INPUT_CHARS = 2000
SNIPPET_CHARS = 300
# Rejections that mean "not a question we'll answer", as opposed to "tell me more"
BLOCKED_CODES = {"malformed", "injection"}


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=MAX_INPUT_CHARS)
    version: str | None = Field(default=None, max_length=20)  # remembered by the frontend
    # Original question still waiting for a version
    pending_query: str | None = Field(default=None, max_length=MAX_INPUT_CHARS)


class Citation(BaseModel):
    title: str
    version: str | None
    doc_type: str
    page_start: int
    page_end: int
    section: str
    snippet: str
    match_type: str


class Step(BaseModel):
    text: str
    sources: list[int]  # 1-based positions in ChatResponse.citations
    grounded: bool  # False: low similarity to what it cites, shown with a "check the manual" hint
    similarity: float


class ChatResponse(BaseModel):
    reply: str
    answer_id: str | None = None  # set on generated answers; the 1-5 survey rates it
    steps: list[Step] = []  # suggested fix, in order, each citing the manual
    version: str | None = None  # resolved version, the frontend sends it back on later turns
    needs_version: bool = False
    blocked: bool = False  # rejected as malformed or a prompt-injection attempt
    suggestions: list[str] = []  # follow-up chips, e.g. version choices
    citations: list[Citation] = []  # manual sections the answer is grounded in


# Starter prompts for the empty chat. Some name a version and some don't, so both flows show up.
STARTER_SUGGESTIONS = [
    "Steam wand isn't producing pressure on my 4.1",
    "Group head is leaking during extraction",
    "What's part number F.3.020?",
    "How do I backflush the group heads?",
    "Boiler pressure gauge reads too high",
    "Installation water requirements",
]


@app.get("/api/hello")
def hello() -> dict[str, str]:
    return {"message": "Hello World from FastAPI"}


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=MAX_INPUT_CHARS)
    version: str  # required: no version -> 422, no search is run
    k: int = Field(default=5, ge=1, le=20)
    doc_type: str | None = None


@app.post("/api/search", response_model=list[SearchResult])
def search_manuals(req: SearchRequest) -> list[SearchResult]:
    # Raw retrieval, for testing matches from /docs before the RAG agent exists.
    # Same text checks as chat, so this isn't a way around them; version comes from the body.
    try:
        draft = validate_query(QueryDraft(message=req.query), TEXT_VALIDATORS)
        return search(draft.message, req.version, k=req.k, doc_type=req.doc_type)
    except QueryRejected as e:
        raise HTTPException(status_code=400, detail=e.reply) from e
    except VersionRequiredError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.get("/api/suggestions")
def suggestions() -> list[str]:
    return STARTER_SUGGESTIONS


@app.post("/api/chat", response_model=ChatResponse)
def chat(req: ChatRequest) -> ChatResponse:
    # Validate before anything is embedded: clean text, no injection, a known version, a question
    try:
        draft = validate_query(QueryDraft(
            message=req.message, pending_query=req.pending_query, request_version=req.version
        ))
    except QueryRejected as e:
        return ChatResponse(
            reply=e.reply,
            version=e.version,
            needs_version=e.code == "needs_version",
            blocked=e.code in BLOCKED_CODES,
            suggestions=e.suggestions,
        )
    except VersionRequiredError as e:
        # Only a tampered client sends an unknown remembered version
        raise HTTPException(status_code=400, detail=str(e)) from e

    results = search(draft.question, draft.version)
    if not results:
        return ChatResponse(
            reply=f"I couldn't find anything about that in the v{draft.version} manuals. "
            "Try describing the symptom differently.",
            version=draft.version,
        )
    try:
        answer = generate_answer(draft.question, draft.version, results)
    except AnswerUnavailable as e:
        logger.warning("answer generation failed: %s", e)
        return ChatResponse(
            reply=f"I couldn't write up a fix right now, but here's what the Linea PB "
            f"v{draft.version} manuals say:",
            version=draft.version,
            citations=[to_citation(r) for r in results],
        )

    report = check_grounding(answer.steps, [r.text for r in results])
    # Show only the sources the steps cite, renumbered 1..n in citation order
    cited = sorted({n for step in report.steps for n in step.sources})
    renumber = {old: new for new, old in enumerate(cited, 1)}
    steps = [
        Step(text=s.text, sources=[renumber[n] for n in s.sources],
             grounded=s.grounded, similarity=s.similarity)
        for s in report.steps
    ]
    if steps:
        citations = [to_citation(results[n - 1]) for n in cited]
        reply = answer.summary
    else:
        # Not covered, or every step was uncited: let the user browse what was found instead.
        # Fixed text, not the model's summary: with no steps to check, a summary could slip
        # in guesses from general knowledge.
        citations = [to_citation(r) for r in results]
        reply = (
            f"The Linea PB v{draft.version} manuals don't cover that directly. "
            "These are the closest sections I found:"
        )

    answer_id = uuid.uuid4().hex
    log_answer({
        "answer_id": answer_id,
        "question": draft.question,
        "version": draft.version,
        # Which model wrote it, so ratings can be compared across models
        "provider": settings.answer_provider,
        "model": model_name(),
        "chunk_ids": [r.chunk_id for r in results],
        "answered": answer.answered,
        "summary": answer.summary,
        "steps": [s.model_dump() for s in steps],
        "dropped_steps": report.dropped,
    })
    return ChatResponse(
        reply=reply,
        answer_id=answer_id,
        version=draft.version,
        steps=steps,
        citations=citations,
        suggestions=answer.follow_ups,
    )


class FeedbackRequest(BaseModel):
    answer_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    rating: int = Field(ge=1, le=5)


@app.post("/api/feedback", status_code=204)
def feedback(req: FeedbackRequest) -> None:
    log_rating(req.answer_id, req.rating)


def to_citation(result: SearchResult) -> Citation:
    snippet = result.text.strip()
    if len(snippet) > SNIPPET_CHARS:
        snippet = snippet[:SNIPPET_CHARS].rsplit(" ", 1)[0] + "…"
    return Citation(
        title=result.title,
        version=result.version,
        doc_type=result.doc_type,
        page_start=result.page_start,
        page_end=result.page_end,
        section=result.section,
        snippet=snippet,
        match_type=result.match_type,
    )
