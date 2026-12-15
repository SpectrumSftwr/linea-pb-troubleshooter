from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from src.config import settings
from src.retrieval.search import SearchResult, VersionRequiredError, search
from src.validation.models import QueryDraft, QueryRejected
from src.validation.pipeline import TEXT_VALIDATORS, validate_query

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


class ChatResponse(BaseModel):
    reply: str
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
    # Retrieval only for now; the RAG agent in src/agents will write the answer from these
    return ChatResponse(
        reply=f"Here's what the Linea PB v{draft.version} manuals say:",
        version=draft.version,
        citations=[to_citation(r) for r in results],
    )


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
