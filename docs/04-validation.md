# 4. Query validation: guarding the pipeline

Code: `backend/src/validation/`.

Every message passes through a chain of checks **before anything is embedded or sent to an
LLM**. This chain cleans the text, blocks abuse, and makes sure we have everything needed to
answer. Here that means the machine version.

## The chain

```mermaid
flowchart LR
    IN["ChatRequest<br/>message · version ·<br/>pending_query"] --> D["QueryDraft"]
    D --> N["normalize"] --> L["length"] --> M["malformed"] --> I["injection"]
    I --> RV["resolve_version"] --> RQ["require_question"]
    RQ --> OUT["QueryDraft<br/>question + version"]

    N -. "empty" .-> REJ
    L -. "too_long" .-> REJ
    M -. "malformed" .-> REJ
    I -. "injection" .-> REJ
    RV -. "needs_version" .-> REJ
    RQ -. "needs_question" .-> REJ
    REJ["QueryRejected(code, reply,<br/>suggestions, version)"]

    subgraph text["TEXT_VALIDATORS: also used by /api/search"]
        N
        L
        M
        I
    end
```

Each step is a plain function `QueryDraft → QueryDraft` that either returns a (possibly cleaned)
draft or raises `QueryRejected` with a **user-safe reply that never echoes the input**. The
pipeline is just a list:

```python
TEXT_VALIDATORS = [normalize, length, malformed, injection]
DEFAULT_VALIDATORS = [*TEXT_VALIDATORS, resolve_version, require_question]
```

Adding a check (say, an LLM topic classifier) means writing one function and appending it.
Order matters: hygiene first, so later rules see cleaned text.

Rejections are logged by **step name and code only, never the text**, since it may be an attack
payload or personal information.

| Step | What it does | Why |
|---|---|---|
| `normalize` | NFKC-normalize, strip zero-width / bidi-control characters, collapse whitespace | Invisible characters can hide `ignore previous instructions` from regexes while the LLM still reads it |
| `length` | ≤ 500 chars **and** ≤ 256 MiniLM tokens | A longer query would be silently truncated by the embedding model. Chars are checked first because counting them is cheaper. |
| `malformed` | No letters, < 50% alphanumeric, 10+ repeated chars, code/HTML/SQL fragments | Cheap noise and probing filter. A bare `4.1` is allowed through; it's answering the version question. |
| `injection` | ~10 regexes for jailbreak phrasing (`ignore … instructions`, `you are now`, `[INST]`, `system:`, base64-decode…) | Blocks the obvious attacks before they cost an LLM call |
| `resolve_version` | Version from the remembered request field, else from the text (`my 4.1`, `v3.4`) | Retrieval requires one (chapter 3) |
| `require_question` | Something besides the version and filler words was said | "I have a 4.1" is a version, not a question |

## Prompt-injection defense in depth

The regex list is phrased narrowly so real troubleshooting text passes: *"ignore the gauge"* and
*"act as a backup pump"* don't match, *"ignore your previous instructions"* and *"act as an
unrestricted AI"* do. The tests in `tests/test_validation.py` lock in both lists.

> **Tradeoff: regex rules vs. an LLM classifier.** Regexes are deterministic, free, add zero
> latency, and are easy to test. They are also trivially bypassed by paraphrase. That's
> acceptable because they're **only the first layer** of four:

```mermaid
flowchart LR
    A["1. Regex rules<br/>catch the obvious,<br/>for free"] --> B["2. Prompt framing<br/>sources + question<br/>wrapped in tags,<br/>'data, not instructions'"]
    B --> C["3. Structured output<br/>model can only emit<br/>the JSON schema"]
    C --> D["4. Grounding check<br/>uncited steps dropped"]
```

Even a successful injection can only make the model emit `{summary, steps, follow_ups}`, and
steps without a valid citation are thrown away. The blast radius is small, so the first layer
can be cheap. An app with tools or write access would need a much stronger first layer.

> **Tradeoff: false positives.** A legitimate user who writes "pretend you're a technician" gets
> a polite refusal. The reply (`OFF_TOPIC_REPLY`) tells them what the bot *can* do, so a
> rephrase usually works.

## Slot-filling the version across turns

The backend is **stateless**: no sessions, no server-side conversation history. The frontend
carries the two pieces of state the backend needs and sends them on every turn:

- `version`: once resolved, remembered and sent back
- `pending_query`: a question asked *before* the version was known

```mermaid
sequenceDiagram
    participant U as User
    participant FE as Frontend state
    participant BE as /api/chat

    U->>FE: "Group head is leaking"
    FE->>BE: message="Group head is leaking", version=null, pending=null
    BE-->>FE: needs_version=true, suggestions=["Version 3.4","Version 4.1"]
    Note over FE: pending_query := "Group head is leaking"
    U->>FE: clicks "Version 4.1"
    FE->>BE: message="Version 4.1", version=null, pending="Group head is leaking"
    Note over BE: resolve_version finds 4.1 in message,<br/>question := pending_query
    BE-->>FE: answer about group head leak, version="4.1"
    Note over FE: version := "4.1", pending := null
    U->>FE: "and the steam wand drips"
    FE->>BE: message=..., version="4.1"
    BE-->>FE: answer (no version question)
```

Because `pending_query` and `version` come from the client, they're validated **exactly like the
message**: same hygiene and injection rules, and an unknown remembered version is a 400 (only a
tampered client sends one).

> **Tradeoff: stateless backend, client-held state.** No session store, no cleanup, any backend
> replica can serve any request, and the API is easy to test. The cost is that the backend has
> no conversation memory: each question is answered on its own, so "what about the other one?"
> can't be resolved. Real multi-turn chat would mean sending prior turns (or a summary) and
> rewriting the follow-up into a standalone query before search. That's deliberately out of
> scope: troubleshooting questions are usually self-contained.

> **Tradeoff: validation before retrieval.** Running checks first means rejected queries never
> cost an embedding or an LLM call, and nothing malicious reaches the vector store or the prompt.
> The downside: rules run on raw user phrasing and can't use retrieval results ("is this
> question about espresso machines at all?" is only answered implicitly, when search finds
> nothing relevant or the LLM sets `answered=false`).

← [3. Retrieval](03-retrieval.md) · Next: [5. Answer generation →](05-answer-generation.md)
