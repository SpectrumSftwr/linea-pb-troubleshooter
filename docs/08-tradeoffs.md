# 8. Tradeoffs: the decision log

Every major decision in this app, in one place. Each row says what was chosen, what it costs,
and **the signal that should make you revisit it**. Chapter links go to the full reasoning.

The overall philosophy: **verifiable over impressive.** When a choice traded answer
fluency against the user's ability to check the answer against the manual, checkability won.

```mermaid
quadrantChart
    title Where the effort went
    x-axis "Generic to any RAG app" --> "Domain-specific"
    y-axis "Low effort" --> "High effort"
    quadrant-1 "Invested here"
    quadrant-2 "Solid defaults"
    quadrant-3 "Kept simple"
    quadrant-4 "Targeted fixes"
    "Structure-aware chunking": [0.75, 0.9]
    "OCR part-number repair": [0.78, 0.72]
    "Version filter and borrowing": [0.8, 0.55]
    "Validation chain": [0.35, 0.7]
    "Grounding check": [0.25, 0.6]
    "Structured output": [0.2, 0.35]
    "Provider adapters": [0.15, 0.3]
    "Exact part-number lane": [0.85, 0.35]
    "Feedback JSONL": [0.1, 0.15]
    "Embedded Chroma": [0.1, 0.1]
    "No reranker or query rewrite": [0.3, 0.08]
```

## Ingestion

| Decision | Chosen | Gave up | Revisit when |
|---|---|---|---|
| Document metadata ([ch. 2](02-ingestion.md#step-1-discover-sources-with-a-registry-not-heuristics)) | Hand-written registry keyed by filename; unknown PDFs fail | Drop-in ingestion of new files | More than a few dozen documents |
| Page selection | Skip covers, TOC, safety/legal pages | Answers to safety-boilerplate questions | Compliance or safety questions are in scope |
| Parsing | Different parser per doc type (Markdown vs. raw text) | One code path | A new doc type doesn't fit either |
| Chunking ([ch. 2](02-ingestion.md#step-3-chunk-keeping-context-intact)) | Structure-aware units, greedy packing, context header, never cross sections | Simplicity: a few hundred lines vs. ~5 for fixed windows | Documents have no reliable structure |
| Chunk size limit | Exact MiniLM token count, fail ingestion if over | Ability to use bigger chunks | Switching to a long-context embedding model |
| OCR repair | Snap to vocabulary only on a unique match | Fixing parts that only exist in the OCR'd catalog | Logs show many unmatched part numbers |
| Re-ingestion | Hash-based incremental; delete-then-add per file | Atomic updates | Ingestion runs while the API serves traffic |

## Retrieval

| Decision | Chosen | Gave up | Revisit when |
|---|---|---|---|
| Embedding model ([ch. 3](03-retrieval.md)) | `all-MiniLM-L6-v2`, local ONNX, free | Retrieval quality of larger/API models; forces 256-token chunks | Ratings show "right topic, wrong passage", or documents aren't sensitive |
| Vector store | Embedded Chroma on disk | Horizontal scaling, concurrent writers | More than one backend replica |
| Version handling | Hard metadata filter, version required | Cross-version answers when one manual is silent | Versions turn out mostly identical |
| Missing docs | Explicit `BORROWED_DOCS` table (v4.1 → v3.8 catalog), unverified | Certainty | Someone confirms or refutes the assumption |
| Identifiers | Exact-match lane for known part numbers via metadata `$contains` | General keyword search (BM25) for other rare tokens | Users search error codes or other identifiers |
| Ranking | Top *k*=5, no reranker, no query rewriting | Precision on vague questions | Low ratings cluster on retrieval misses |

## Validation & safety

| Decision | Chosen | Gave up | Revisit when |
|---|---|---|---|
| Where checks run ([ch. 4](04-validation.md)) | Before any embedding or LLM call | Using retrieval results to judge relevance | Off-topic questions get through often |
| Injection detection | Regex rules as layer 1 of 4 | Robustness to paraphrased attacks | The bot gains tools, write access, or private data |
| Logging rejections | Step + code + length, never text | Debugging specific false positives | Real users complain of wrongful blocks (add opt-in sampling) |
| Conversation state | Stateless backend; client holds `version` + `pending_query` | Follow-up questions that refer to earlier turns | Users ask "what about the other one?" |
| Errors | Always 200 with a shaped reply; HTTP errors only for broken or tampered clients | REST purity | Third parties consume the API |

## Generation

| Decision | Chosen | Gave up | Revisit when |
|---|---|---|---|
| Knowledge scope ([ch. 5](05-answer-generation.md)) | Excerpts only; every step cites | Helpful general knowledge | Never for a repair bot; maybe for a general assistant |
| Output format | JSON schema-constrained | Token streaming; perceived latency | Answers get long, or users abandon while waiting |
| LLM integration | Two hand-written adapters behind one function type | Framework conveniences | More than ~3 providers, or tool use / agents |
| Default provider | Local Ollama | Out-of-the-box quality | Deploying for real users |
| LLM failure | Fall back to showing raw manual sections | Nothing; retrieval alone is useful | — |
| Grounding check | Embedding similarity, reusing MiniLM | Catching meaning flips ("do not open" → "open") | Flagged steps keep getting high ratings, or bad steps keep passing |
| Low-similarity steps | Flag, don't drop; threshold 0.35, uncalibrated | Certainty that the threshold is right | You have a few hundred rated answers; tune it |
| No cited steps | Discard the model's summary too, show fixed text | A possibly-useful summary | — |

## Frontend & operations

| Decision | Chosen | Gave up | Revisit when |
|---|---|---|---|
| API types ([ch. 6](06-frontend.md)) | Hand-mirrored in `api.ts` | Compile-time guarantee of matching the backend | More endpoints, or the types drift once |
| Client state | In memory | Surviving a refresh | Users lose context and complain |
| Feedback ([ch. 7](07-feedback-and-testing.md)) | Append-only JSONL, 1–5 scale | Querying, multi-process writes | More than one replica |
| Tests | Fakes at every stage boundary; no model needed | Testing answer *quality* | You change prompts, models or chunking (add evals) |
| Deployment | Docker Compose; Ollama on the host | Single-command GPU setup | Deploying to a Linux GPU server (containerize Ollama there) |

## If you build your own: a checklist

Taking the lessons out of this repo, in the order they bite:

1. **Look at your parsed text before anything else.** Print a few pages of parser output. Most
   quality problems are visible here.
2. **Chunk by structure, not by character count**, if your documents have structure. Put a
   breadcrumb header on every chunk.
3. **Know your embedding model's token limit** and enforce it with the model's own tokenizer.
4. **Store the metadata you'll filter on** (product, version, doc type), and filter hard when a
   wrong-context answer is dangerous.
5. **Handle identifiers separately.** Embeddings don't do exact match.
6. **Validate before you spend.** Cheap checks before embedding and LLM calls.
7. **Make the model cite, and check the citations.** Number the sources, require source IDs per
   claim, drop claims with no valid source.
8. **Use structured output** if your UI needs structure.
9. **Design the failure path first.** What does the user see when the LLM is down?
10. **Log question → chunks → answer → rating from day one.** You can't tune what you didn't
    record.
11. **Keep every external dependency behind one module**, so tests can fake it and you can swap it.

← [7. Feedback & testing](07-feedback-and-testing.md) · [Back to contents](README.md)
