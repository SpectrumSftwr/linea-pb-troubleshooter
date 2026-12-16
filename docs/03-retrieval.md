# 3. Retrieval: finding the right passage

Code: `backend/src/retrieval/`. Try it raw at `POST /api/search` from http://localhost:8000/docs.

## Embeddings in one paragraph

An embedding model maps text to a vector (here, 384 numbers) so that texts with similar
*meaning* end up close together. "Steam wand has no pressure" and "insufficient steam output
from the wand" share few words but land near each other. Search then means: embed the
question, ask the vector store for the *k* nearest chunk vectors (cosine distance), return those
chunks.

Both sides **must use the same model**. That's why `embeddings.py` is the only place the model
is chosen, and why the Chroma collection refuses to open with a different one (chapter 2).

## The search function

`search(query, version, k=5)` in `search.py` does three things:

```mermaid
flowchart TD
    Q["query, version"] --> V{"version known?"}
    V -- no --> ERR["VersionRequiredError<br/>(no search runs)"]
    V -- yes --> W["build_where(version)<br/>version = v<br/>OR version_agnostic<br/>OR borrowed doc type"]
    W --> E["embed_query(query)<br/>once, reused below"]
    E --> T{"known part numbers<br/>in query?<br/>(confusion-aware)"}
    T -- yes --> X["Chroma query:<br/>where AND exact_terms contains term<br/>→ match_type = exact"]
    T -- no --> S
    X --> C{"fewer than k?"}
    C -- yes --> S["Chroma query: where<br/>→ match_type = semantic<br/>(skip ids already found)"]
    C -- no --> R["top k SearchResult"]
    S --> R
```

### 1. Metadata filtering: the version is mandatory

The Linea PB v3.4 and v4.1 manuals describe *different machines*. A semantically perfect match
from the wrong version is a wrong answer, and possibly an unsafe one. So every search is
filtered:

```python
{"$or": [
    {"version": "4.1"},                                  # this machine's docs
    {"version_agnostic": True},                          # e.g. the install guide
    {"$and": [{"version": "3.8"}, {"doc_type": "parts_catalog"}]},  # borrowed, see below
]}
```

**Borrowed documents.** There's no v4.1 parts catalog, so `BORROWED_DOCS` in `sources.py` says
v4.1 searches also include the v3.8 catalog. Citations still show "v3.8", so the user can see
where it came from.

> **Tradeoff: hard filter vs. soft boosting.** Filtering means a v3.4 user *never* sees v4.1
> content, even when v3.4's manual is silent and v4.1's would help. Boosting (search everything,
> rank own-version higher) would recover those cases but reintroduce the "right answer, wrong
> machine" risk. For equipment repair, being silent is safer than being confidently wrong.
> The borrowed-docs table is the escape hatch for known gaps, and it's flagged in code as an
> unverified assumption.

> **Tradeoff: requiring a version at all.** It adds a conversational turn ("Which version is
> your machine?") for users who didn't say. Chapter 4 shows how that turn is made cheap: the
> question is remembered and answered as soon as the version arrives.

### 2. Exact matching for identifiers

Embeddings are bad at identifiers. To MiniLM, `F.3.020` and `F.3.021` are nearly the same
string, and "What's part number F.3.020?" is mostly about the words "part number". Semantic
search alone returns *some* parts table, rarely the right row.

So before semantic search, `extract_exact_terms` scans the query for tokens that are **actual
known part numbers** (looked up in `part_numbers.json` via the same OCR-confusion key used at
ingestion, so `f.3.020` or `i.1.005` still match). If any are found, the first query is
restricted to chunks whose `exact_terms` list contains one, then ranked semantically within
that set. If that yields fewer than *k* results, plain semantic results top it up.

Only tokens that *are* catalog part numbers count, so `3/8"` (a pipe size) or `93.8` (a
temperature) never trigger exact matching.

> **Tradeoff: a targeted exact-match lane vs. full hybrid search (BM25 + vectors).** Hybrid
> search with a keyword index would also catch error codes, model names and other rare tokens,
> at the cost of a second index and a score-fusion step (e.g. reciprocal rank fusion) to tune.
> Here the only identifiers that matter are part numbers, and we know the complete set at
> ingestion time, so a metadata `$contains` filter gets exact precision with zero extra
> infrastructure. If you can't enumerate your identifiers, use hybrid search.

### 3. Semantic ranking

The plain path: nearest *k*=5 chunks by cosine distance, within the version filter.

> **Tradeoff: k = 5, no reranker.** Five 256-token chunks is ~1.3k tokens of context, small
> enough for a 7B local model's context window and cheap on an API. A cross-encoder reranker
> (retrieve 30, rerank to 5) typically improves precision noticeably, but adds another model and
> latency. It's the first thing to add if ratings show "right topic, wrong passage" failures.

> **Tradeoff: embedding the raw question.** No query rewriting, no HyDE, no multi-query
> expansion. These help with vague questions but cost an extra LLM call before search, doubling
> latency on a local model. The context headers on chunks (chapter 2) do much of the same work
> from the document side for free.

## What comes out

```python
@dataclass
class SearchResult:
    chunk_id: str
    text: str            # without the context header
    distance: float      # cosine distance, 0 = identical
    match_type: str      # "exact" | "semantic"
    title: str; version: str | None; doc_type: str
    page_start: int; page_end: int; section: str
```

Everything the next stages need is here: the text for the LLM, and title, pages and section
for the citation the user will see.

← [2. Ingestion](02-ingestion.md) · Next: [4. Query validation →](04-validation.md)
