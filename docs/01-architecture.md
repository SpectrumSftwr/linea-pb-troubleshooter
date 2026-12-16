# 1. Architecture

## The two halves of every RAG system

A RAG app is really two programs that share a database:

- **Offline (ingestion)** runs when documents change: PDFs → text → chunks → vectors → store.
- **Online (query time)** runs on every message: question → validate → search → LLM → answer.

Keeping them separate matters. Ingestion is slow (parsing PDFs, embedding thousands of chunks)
and runs rarely, so it is a CLI command, not something the API does on startup. Query time has to
be fast and is called constantly.

```mermaid
flowchart TB
    subgraph offline["Offline: ingestion CLI  (python -m src.ingestion.pipeline)"]
        direction LR
        PDF[("PDF manuals<br/>data/manuals")] --> REG["sources.py<br/>registry: type, version,<br/>pages to skip"]
        REG --> PARSE["parser.py<br/>PDF → per-page text"]
        PARSE --> CHUNK["chunker.py<br/>text → chunks ≤ 256 tokens<br/>+ context header"]
        CHUNK --> EMB1["embeddings.py<br/>MiniLM (local ONNX)"]
    end

    EMB1 --> VS[("Chroma vector store<br/>data/vectorstore<br/>+ part_numbers.json")]

    subgraph online["Online: FastAPI  (POST /api/chat)"]
        direction LR
        VAL["validation/<br/>hygiene, injection,<br/>version slot"] --> SEARCH["retrieval/search.py<br/>filter + exact + semantic"]
        SEARCH --> GEN["agents/answer.py<br/>prompt → LLM → JSON"]
        GEN --> GROUND["agents/grounding.py<br/>step ↔ source similarity"]
    end

    VS --> SEARCH
    UI["React UI<br/>(Vite)"] <-->|JSON over HTTP| VAL
    GEN <--> LLM{{"LLM provider<br/>Ollama (local) or<br/>Claude API"}}
    GROUND --> LOG[("data/feedback<br/>answers.jsonl<br/>ratings.jsonl")]
    UI -->|POST /api/feedback| LOG
```

## Deployment view

Everything runs from one `docker compose up`. The LLM is the only thing that may live outside
Docker.

```mermaid
flowchart LR
    subgraph host["Your machine"]
        subgraph docker["Docker Compose"]
            FE["frontend<br/>Vite dev server :5173"]
            BE["backend<br/>FastAPI + uvicorn :8000<br/>Chroma (embedded)<br/>MiniLM (embedded)"]
        end
        OLL["Ollama :11434<br/>(on the host, uses GPU)"]
        DATA[("./backend/data<br/>manuals, vectorstore,<br/>feedback (bind mount)")]
    end
    Browser --> FE
    Browser -->|fetch| BE
    BE -->|host.docker.internal| OLL
    BE -.->|or HTTPS| CLAUDE["Anthropic API"]
    BE --- DATA
```

Note that the **browser** calls the backend directly (`VITE_API_URL=http://localhost:8000`), not
through the frontend container. That's why the backend needs CORS configured
(`settings.cors_origins`).

> **Tradeoff: embedded Chroma vs. a vector DB server.** Chroma runs *inside* the backend process
> and persists to a folder. Zero extra services, trivial to reset (`--rebuild`), perfect for a few
> thousand chunks. The cost: only one process can write at a time, and you can't scale the API
> horizontally against it. For multi-replica deployments, move to Chroma server, pgvector, or a
> hosted vector DB; `retrieval/store.py` is the only module that talks to Chroma, so that's
> one file to change.

> **Tradeoff: Ollama on the host, not in a container.** Docker Desktop on macOS can't pass the
> Apple GPU into containers, so a containerized Ollama would run CPU-only and be several times
> slower. Running it on the host and reaching it via `host.docker.internal` keeps GPU speed at the
> cost of one manual install step.

## The life of one chat message

Here is everything that happens when a user types *"Steam wand isn't producing pressure on my
4.1"*:

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant UI as React App
    participant API as FastAPI /api/chat
    participant V as Validation pipeline
    participant S as Search
    participant DB as Chroma
    participant L as LLM
    participant G as Grounding check
    participant F as Feedback log

    U->>UI: types question
    UI->>API: {message, version: null, pending_query: null}
    API->>V: QueryDraft
    V->>V: normalize → length → malformed → injection
    V->>V: resolve_version ("4.1" found in text)
    V->>V: require_question (has substance)
    V-->>API: draft(question, version="4.1")
    API->>S: search(question, "4.1")
    S->>S: embed query once (MiniLM)
    S->>DB: exact part-number query (if any)
    S->>DB: semantic query, where version=4.1 OR agnostic OR borrowed
    DB-->>S: top 5 chunks
    S-->>API: SearchResult[5]
    API->>L: system prompt, numbered source blocks, question, JSON schema
    L-->>API: {answered, summary, steps[{text, sources}], follow_ups}
    API->>G: steps + source texts
    G-->>API: drop uncited steps, score the rest
    API->>F: append answers.jsonl
    API-->>UI: {reply, steps, citations (renumbered), suggestions, answer_id, version}
    UI->>UI: remember version, render steps + [n] links
    U->>UI: clicks rating 4
    UI->>API: POST /api/feedback {answer_id, rating}
    API->>F: append ratings.jsonl
```

Every arrow has a failure path, and the app degrades gently instead of erroring out:

```mermaid
flowchart TD
    A["Message arrives"] --> B{"Valid?"}
    B -- "malformed / injection" --> B1["blocked=true<br/>polite refusal"]
    B -- "no version" --> B2["needs_version=true<br/>version chips;<br/>question kept as pending_query"]
    B -- "version only" --> B3["'What issue are you seeing?'"]
    B -- yes --> C{"Search hits?"}
    C -- none --> C1["'Try describing it differently'"]
    C -- yes --> D{"LLM answered?"}
    D -- "unreachable / timeout /<br/>bad JSON / refusal" --> D1["Fallback: show the<br/>raw manual sections"]
    D -- yes --> E{"Any cited steps<br/>survive grounding?"}
    E -- no --> E1["Fixed text:<br/>'manuals don't cover that directly'<br/>+ closest sections"]
    E -- yes --> F["Summary + cited steps<br/>+ rating widget"]
```

> **Tradeoff: always return 200 with a shaped reply.** `/api/chat` almost never returns an HTTP
> error; rejections come back as a normal `ChatResponse` with flags (`blocked`, `needs_version`).
> The frontend stays simple, since every response renders the same way, and the user always gets a
> sentence instead of "HTTP 400". HTTP errors are reserved for things only a broken or tampered
> client sends (oversized body → 422, unknown remembered version → 400).

## Module map

```
backend/src/
├── config.py              every tunable in one Settings class (env-overridable)
├── api/main.py            HTTP layer: request/response models, orchestration of the stages
├── ingestion/             OFFLINE
│   ├── sources.py         registry of known PDFs + version rules
│   ├── parser.py          PDF → PageText
│   ├── chunker.py         PageText → Chunk, one strategy per document type
│   ├── ocr_cleanup.py     repair OCR errors in part numbers
│   ├── models.py          ManualSource, PageText, Chunk
│   └── pipeline.py        CLI entry point
├── retrieval/             SHARED by offline and online
│   ├── embeddings.py      the ONE place the embedding model is chosen
│   ├── store.py           the ONE module that talks to Chroma
│   └── search.py          filters, exact-term matching, semantic ranking
├── validation/            ONLINE, before anything is embedded
│   ├── models.py          QueryDraft, QueryRejected, Validator protocol
│   ├── rules.py           the individual checks
│   └── pipeline.py        ordered list of checks
└── agents/                ONLINE, after retrieval
    ├── answer.py          prompt, JSON schema, parse
    ├── providers.py       Ollama / Anthropic adapters
    ├── grounding.py       does each step match what it cites?
    └── feedback.py        JSONL logs

frontend/src/
├── api.ts                 typed client, mirrors the backend response models
├── App.tsx                conversation state (messages, version, pending query)
└── components/            ChatWindow, MessageBubble (steps + citations), Rating, ...
```

Two design rules show up everywhere:

1. **One owner per external dependency.** Only `embeddings.py` knows the embedding model, only
   `store.py` imports `chromadb`, only `providers.py` talks to an LLM. Swapping any of them is a
   local change.
2. **Each stage has typed inputs and outputs.** `PageText → Chunk → SearchResult → Answer →
   GroundingReport → ChatResponse`. Each stage can be unit-tested by handing it the previous
   stage's type, without running the real stage before it.

Next: [2. Ingestion →](02-ingestion.md)
