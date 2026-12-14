from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from src.config import settings
from src.retrieval.search import SearchResult, VersionRequiredError, search

app = FastAPI(title=settings.app_name)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_methods=["*"],
    allow_headers=["*"],
)


class ChatRequest(BaseModel):
    message: str


class ChatResponse(BaseModel):
    reply: str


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


@app.post("/api/chat", response_model=ChatResponse)
def chat(req: ChatRequest) -> ChatResponse:
    # Placeholder until the RAG agent in src/agents is wired up
    return ChatResponse(reply=f"You said: {req.message}")
