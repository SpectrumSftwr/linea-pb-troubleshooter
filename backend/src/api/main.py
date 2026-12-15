from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from src.config import settings
from src.ingestion.sources import machine_versions
from src.retrieval.search import (
    SearchResult,
    VersionRequiredError,
    extract_version,
    search,
    validate_version,
)

app = FastAPI(title=settings.app_name)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_methods=["*"],
    allow_headers=["*"],
)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1)
    version: str | None = None  # remembered by the frontend once resolved
    pending_query: str | None = None  # original question still waiting for a version


class ChatResponse(BaseModel):
    reply: str
    version: str | None = None  # resolved version, the frontend sends it back on later turns
    needs_version: bool = False
    suggestions: list[str] = []  # follow-up chips, e.g. version choices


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
    query: str = Field(min_length=1)
    version: str  # required: no version -> 422, no search is run
    k: int = Field(default=5, ge=1, le=20)
    doc_type: str | None = None


@app.post("/api/search", response_model=list[SearchResult])
def search_manuals(req: SearchRequest) -> list[SearchResult]:
    # Raw retrieval, for testing matches from /docs before the RAG agent exists
    try:
        return search(req.query, req.version, k=req.k, doc_type=req.doc_type)
    except VersionRequiredError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.get("/api/suggestions")
def suggestions() -> list[str]:
    return STARTER_SUGGESTIONS


@app.post("/api/chat", response_model=ChatResponse)
def chat(req: ChatRequest) -> ChatResponse:
    # Search is version-scoped, so ask for the version before answering
    try:
        version = validate_version(req.version) if req.version else extract_version(req.message)
    except VersionRequiredError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    if version is None:
        return ChatResponse(
            reply="Which Linea PB version is your machine? It's on the manual cover or serial plate.",
            needs_version=True,
            suggestions=[f"Version {v}" for v in machine_versions()],
        )

    # If the user was answering the version question, answer their original question
    question = req.pending_query or req.message
    # Placeholder until the RAG agent in src/agents is wired up
    return ChatResponse(reply=f"[v{version}] You said: {question}", version=version)
