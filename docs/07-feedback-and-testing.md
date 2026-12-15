# 7. Feedback & testing

## Feedback: the data you'll need later

You can't improve an LLM app by intuition. Every tunable in this repo (the grounding threshold,
*k*, the model, the prompt) needs real questions and real outcomes to tune against. So from day
one, the app logs both.

```mermaid
flowchart LR
    CHAT["/api/chat"] -->|"answer_id, question, version,<br/>provider, model, chunk_ids,<br/>answered, summary,<br/>steps (+ similarity, grounded),<br/>dropped_steps"| A[("answers.jsonl")]
    UI["Rating widget<br/>'Did this help?' 1–5"] -->|"POST /api/feedback<br/>answer_id, rating"| RT[("ratings.jsonl")]
    A -. "join on answer_id<br/>(latest rating wins)" .- RT
    A & RT --> Q["Questions you can now answer:<br/>• qwen 7B vs 14B vs Claude?<br/>• does low similarity predict low ratings?<br/>• which chunks show up in bad answers?<br/>• how often is answered=false?"]
```

`feedback.py` is ~30 lines: append one JSON object per line to a file, under a thread lock
(FastAPI runs sync endpoints in a thread pool). Files live in `backend/data/feedback/`,
git-ignored.

**Recording the provider and model on every answer** turns ordinary usage into a model
comparison: run a week on `qwen2.5:7b`, switch `.env` to `qwen2.5:14b`, compare average ratings.

> **Tradeoff: JSONL files vs. a database.** Append-only files need no schema migration, no
> service, and load straight into pandas (`pd.read_json(path, lines=True)`). They don't support
> concurrent writers across processes, querying, or retention policies. When the app runs on
> more than one replica, move both logs to a table.

> **Tradeoff: a 1–5 scale vs. thumbs up/down.** Five points ("Not at all" … "Fixed it") separate
> "partially helpful" from "useless," which matters for tuning a threshold. Thumbs get more
> responses because they're less effort. Re-rating is allowed; the latest rating wins.

> **Privacy note.** `answers.jsonl` stores user questions verbatim. That's fine for a local
> demo; anywhere real, it needs a retention policy and a mention in your privacy notice.
> (Rejected queries are never logged, see chapter 4.)

The empty `backend/evals/` folder is where an **offline eval set** goes: a list of questions
with the expected manual section for each, run against search and generation on every change.
The feedback log is the natural source for it, since low-rated real questions make the best test
cases.

## Testing an LLM app without an LLM

```bash
cd backend && uv sync && uv run pytest
```

The test suite runs in seconds with **no Chroma, no embedding download, no Ollama, no API key**.
The typed stage boundaries from chapter 1 make that possible: each stage's dependencies are
replaced with fakes that return the previous stage's type.

```mermaid
flowchart TB
    subgraph real["Production"]
        direction LR
        V1["validation"] --> S1["search<br/>(Chroma + MiniLM)"] --> G1["generate_answer<br/>(LLM)"] --> C1["check_grounding<br/>(MiniLM)"]
    end
    subgraph test["test_api.py"]
        direction LR
        V2["validation<br/>(real)"] --> S2["fake_search<br/>records (question, version),<br/>returns fixed hits"] --> G2["fake_answer<br/>fixed Answer"] --> C2["fake grounding<br/>all grounded"]
    end
```

| Test file | Tests | Approach |
|---|---|---|
| `test_validation.py` | Each rule; injection phrases that must block **and** troubleshooting phrases that must pass | Pure functions, no fakes needed |
| `test_api.py` | The whole `/api/chat` flow: version slot-filling, pending query, blocking before search, renumbering, fallbacks, logging | `monkeypatch` search / answer / grounding; `fake_search` records calls so tests can assert that a blocked query **never reached search** |
| `test_answer.py` | Grounding logic; prompt escaping; Ollama request shape and every failure mode | A **toy embedding** (one dimension per keyword) makes similarity predictable; `httpx2.MockTransport` fakes Ollama |
| `test_search.py` | Version validation, `where` filter shape, part-number extraction (`3/8` and `93.8` must *not* match) | A small in-memory part-number index |
| `test_chunker.py` | Packing never overflows, never splits a fitting unit, heading classification, cross-page sections | A whitespace token counter instead of MiniLM |
| `test_ocr_cleanup.py` | Vocabulary snap, ambiguity handling, dimension fixes | Pure functions |

The toy embedding from `test_answer.py` is worth copying into your own projects:

```python
KEYWORDS = ["gasket", "steam", "pump", "boiler"]

def embed(texts):
    return [[float(k in t.lower()) for k in KEYWORDS] for t in texts]
```

It makes "this step cites the wrong source" a deterministic unit test instead of a flaky
property of a neural network. `check_grounding` accepts `embed=` as a parameter for exactly this
reason.

> **Tradeoff: what the unit tests don't cover.** They prove the *plumbing* is right: filters,
> fallbacks, citations and rejection paths. They say nothing about whether answers are *good*,
> which depends on real PDFs, real embeddings and a real model. That's the job of the eval set and
> the ratings above. Keep the two separate: fast deterministic tests on every commit, slower
> quality evals on prompt, model or chunking changes.

← [6. Frontend](06-frontend.md) · Next: [8. Tradeoffs →](08-tradeoffs.md)
