# 6. Frontend: a chat UI that shows its work

Code: `frontend/src/`. React 19 + Vite + TypeScript, CSS Modules, `motion` for animation. No UI
kit, no state library.

## Components

```mermaid
flowchart TB
    App["App.tsx<br/>state: messages, loading,<br/>version, pendingQuery"]
    App --> Header["header<br/>version badge ✕ to clear"]
    App --> Hero["hero (empty chat)<br/>title + starter chips"]
    App --> CW["ChatWindow<br/>auto-scroll"]
    App --> CI["ChatInput<br/>placeholder changes when<br/>a version is pending"]
    CW --> MB["MessageBubble × n"]
    CW --> SC["SuggestionChips<br/>latest reply only"]
    CW --> TI["TypingIndicator"]
    MB --> Steps["ordered steps<br/>[n] buttons · weak-grounding hint"]
    MB --> Cites["citations<br/>&lt;details&gt; title · version · pages · section · snippet"]
    MB --> R["Rating 1–5<br/>(generated answers only)"]
    API["api.ts<br/>typed fetch client"] -.- App
    API -.- R
```

## The contract: mirror the backend types

`api.ts` declares `ChatRequest`, `ChatResponse`, `Step` and `Citation` to match the pydantic
models in `backend/src/api/main.py` field for field. The response is designed so the UI never
has to interpret prose:

| Field | Drives |
|---|---|
| `reply` | the bubble's text |
| `steps[]` with `sources[]`, `grounded` | numbered list, `[n]` buttons, "double-check it in the manual" hint |
| `citations[]` | expandable source cards; `[n]` in a step opens and scrolls to card *n* |
| `suggestions[]` | clickable chips (version choices, or the model's follow-ups) |
| `needs_version`, `version` | conversation state (below) |
| `blocked` | the request was refused |
| `answer_id` | shows the rating widget; sent back with the score |

> **Tradeoff: hand-written types vs. generated ones.** FastAPI publishes an OpenAPI schema at
> `/openapi.json`, and tools like `openapi-typescript` can generate `api.ts` from it so the two
> can't drift. With four small types, hand-writing them is simpler and keeps the build free of a
> codegen step. Past a handful of endpoints, generate them.

## Conversation state lives in the client

`App.tsx` owns everything the stateless backend needs (chapter 4):

```mermaid
stateDiagram-v2
    [*] --> NoVersion
    NoVersion --> AwaitingVersion: reply.needs_version<br/>pendingQuery := question
    AwaitingVersion --> AwaitingVersion: needs_version again
    AwaitingVersion --> HasVersion: reply.version set<br/>pendingQuery := null
    NoVersion --> HasVersion: version found in message
    HasVersion --> HasVersion: every turn sends version
    HasVersion --> NoVersion: user clicks ✕ on badge
```

Rejected replies (blocked, too long) carry no version, so the client keeps the one it
remembered. A network error appends an error bubble with a **Retry** chip that resends the last
message without echoing it again.

> **Tradeoff: in-memory state.** A page refresh forgets the conversation and the version. For a
> demo that's fine; persisting `version` to `localStorage` would be a one-line improvement, and
> persisting history would only matter once the backend actually uses history.

## Making trust visible

The UI's job in a RAG app is to make verification effortless:

- **Every step has `[n]` links** that open the exact manual section, with the page range, so a
  user can check it against the paper manual.
- **Only cited sources are shown, renumbered 1..n** (done server-side), so the source list
  isn't padded with sections the answer didn't use.
- **Weakly grounded steps carry an inline warning** instead of being silently trusted or
  silently removed.
- **The version badge** in the header always shows which machine the answers are for.

> **Tradeoff: citations as collapsed `<details>`.** Collapsed cards keep long answers scannable
> and use native, accessible disclosure, at the cost of one click to see the snippet. The `[n]`
> buttons remove that click for the sources a user actually cares about.

## Small things that matter

- **Starter chips** on the empty screen are served by `GET /api/suggestions`, not hard-coded in
  the UI. Some name a version and some don't, so first-time users see both flows.
- **`MotionConfig reducedMotion="user"`** respects the OS "reduce motion" setting for every
  animation in one place.
- The composer is a shared `layoutId`, so it glides from the center of the hero to the footer
  when the first message is sent.

← [5. Answer generation](05-answer-generation.md) · Next: [7. Feedback & testing →](07-feedback-and-testing.md)
