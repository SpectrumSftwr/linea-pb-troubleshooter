# Building a RAG Troubleshooting Chatbot: a guided tour

This folder teaches you how to build an AI chatbot that answers questions from a fixed set of
documents, using this repo as the worked example. The bot troubleshoots La Marzocco Linea PB
espresso machines from their PDF manuals, but nothing about the design is coffee-specific: swap
the PDFs and the domain rules and you have a support bot for routers, cars or internal runbooks.

Each chapter explains one stage of the system: what it does, how the code does it, and
**the tradeoffs**, meaning what we chose, what we gave up, and when you'd choose differently.

## Reading order

| # | Chapter | You'll learn |
|---|---------|--------------|
| 1 | [Architecture](01-architecture.md) | The big picture: components, the life of one chat message, module map |
| 2 | [Ingestion](02-ingestion.md) | Turning messy PDFs into clean, self-contained chunks with metadata |
| 3 | [Retrieval](03-retrieval.md) | Embeddings, vector search, metadata filters, exact-match for part numbers |
| 4 | [Query validation](04-validation.md) | Guarding the pipeline: hygiene, prompt-injection, slot-filling the version |
| 5 | [Answer generation](05-answer-generation.md) | Prompting for cited answers, structured output, swappable LLMs, grounding checks |
| 6 | [Frontend](06-frontend.md) | A chat UI that shows its sources and carries conversation state |
| 7 | [Feedback & testing](07-feedback-and-testing.md) | Logging answers and ratings, testing an LLM app without an LLM |
| 8 | [Tradeoffs](08-tradeoffs.md) | Every major decision in one place, with when to revisit it |

If you only have ten minutes, read chapter 1 and chapter 8.

## What "RAG" means here

**Retrieval-Augmented Generation**: instead of trusting what an LLM memorized, you
1. **retrieve** the few passages of *your* documents most relevant to the question, then
2. **generate** an answer by handing those passages to the LLM with instructions to use only them.

```mermaid
flowchart LR
    Q["User question"] --> R["Retrieve<br/>top-k manual passages"]
    R --> G["Generate<br/>LLM writes answer<br/>from passages only"]
    G --> A["Answer + citations"]
    D[("Manuals<br/>(pre-indexed)")] -.-> R
```

The hard parts are rarely the LLM call. They are: getting clean text out of PDFs (ch. 2),
finding the *right* passage (ch. 3), refusing what you shouldn't answer (ch. 4), and proving the
answer came from the passage (ch. 5). This guide spends its time accordingly.

## Running the example

See the [project README](../README.md) for setup. The short version:

```bash
cp .env.example .env
docker compose up --build
docker compose exec backend python -m src.ingestion.pipeline
open http://localhost:5173
```
