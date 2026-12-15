# 2. Ingestion: from PDFs to searchable chunks

> Garbage in, garbage retrieved. Most "the chatbot gave a wrong answer" bugs are ingestion bugs:
> the right text was never in the index, or it was split so that no chunk contained the whole
> answer.

Code: `backend/src/ingestion/`. Run with
`docker compose exec backend python -m src.ingestion.pipeline [--rebuild]`.

## The pipeline

```mermaid
flowchart LR
    subgraph discover["1. Discover"]
        A["data/manuals/*.pdf"] --> B["MANUAL_REGISTRY<br/>(sources.py)"]
        B --> C["ManualSource<br/>type · title · version<br/>skip_pages · file_hash"]
    end
    subgraph parse["2. Parse"]
        C --> D{"doc_type?"}
        D -- "manual / install" --> E["PyMuPDF4LLM<br/>→ Markdown"]
        D -- "parts catalog" --> F["PyMuPDF raw text"]
        E --> G["clean_markdown<br/>strip furniture"]
    end
    subgraph chunk["3. Chunk"]
        G --> H["Operating manual:<br/>heading-aware"]
        G --> I["Install guide:<br/>per page"]
        F --> J["Parts catalog:<br/>row per part<br/>+ OCR repair"]
    end
    subgraph store["4. Embed + store"]
        H & I & J --> K["assert_fits<br/>≤ 256 tokens"]
        K --> L[("Chroma<br/>delete-then-add<br/>per file")]
        J --> M[("part_numbers.json")]
    end
```

## Step 1: Discover sources with a registry, not heuristics

`sources.py` holds a hand-written `MANUAL_REGISTRY` keyed by filename:

```python
"MAN.10.1.03_LINEAPB_EN_V4.1_ONLINE-1.pdf": SourceSpec(
    DocType.OPERATING_MANUAL, "Linea PB Operating Manual", "4.1",
    skip_pages=frozenset(range(1, 8))),
```

Each entry says what kind of document it is, its human title (used in citations), which machine
version it applies to, and which pages to skip (covers, table of contents, legal/safety
boilerplate). An unknown PDF in the folder **fails ingestion loudly** instead of being indexed
with guessed metadata.

> **Tradeoff: a manual registry vs. automatic metadata extraction.** With five PDFs, a
> ten-line dict beats any classifier: it's exact, reviewable in a PR, and makes the
> `version` filter (chapter 3) trustworthy. The cost is a code change for every new document.
> Past a few dozen documents, extract metadata automatically (filename patterns, first-page
> text, or an LLM pass) and keep the registry as a set of overrides.

> **Tradeoff: skipping pages.** Safety warnings and tables of contents are full of keywords
> ("pressure", "boiler", "steam") and would outrank the real procedure in search. Dropping them
> makes retrieval sharper. The risk is that a user who asks a safety question gets nothing from
> those pages. For a troubleshooting bot that's acceptable; for a compliance bot it would not be.

Each source also gets a `file_hash` (sha256). Re-running ingestion skips PDFs whose hash already
matches what's stored, so ingestion is **incremental** by default.

## Step 2: Parse, with a parser per document type

There is no universal "PDF to text". This repo uses two strategies (`parser.py`):

| Document | Parser | Why |
|---|---|---|
| Operating manuals, install guide | **PyMuPDF4LLM → Markdown** | Turns font sizes into `#` headings and layout tables into Markdown tables. The chunker splits on that structure. |
| Parts catalogs | **PyMuPDF raw text** | PyMuPDF4LLM mangled these: it interleaved the clean table with an OCR'd duplicate (v3.8) and dropped spaces between words (v3.4). The raw text layer gives clean `item / part number / description` lines. |

`clean_markdown` then strips noise that would pollute embeddings: page numbers, the "EN" language
tab, formatting markup, and short picture labels (picture text over 25 chars, like the electrical
specs table, is kept).

> **Tradeoff: OCR off.** Every PDF here already has a text layer, and the Tesseract fallback is
> slow. If your corpus includes scans, you need OCR, and then you inherit OCR errors (see the
> part-number repair below).

## Step 3: Chunk, keeping context intact

This is the most important design decision in the app. The embedding model, `all-MiniLM-L6-v2`,
has a **hard 256-token input limit**: anything longer is silently truncated, so the end of a long
chunk is never searchable. Meanwhile, chunks that are too small lose their meaning ("Turn the
knob clockwise." *Which* knob?).

The chunker's rules (from the docstring at the top of `chunker.py`):

1. **Build chunks from whole units**: a paragraph, a list item, a procedure step, a table row.
   A unit is never split unless it alone is over the limit.
2. **Pack units greedily, in order**, closing the chunk right before the next unit would overflow.
3. **Never cross a section boundary.** A new heading always starts a new chunk.
4. **Prefix every chunk with a context header**, the breadcrumb of where it came from:

```
Linea PB Operating Manual v4.1 > Technical Programming > Filter Alarm
<the chunk's text>
```

```mermaid
flowchart LR
    subgraph units["Units in one section (tokens)"]
        U1["step 1 · 90"] --> U2["step 2 · 80"] --> U3["step 3 · 70"] --> U4["step 4 · 60"]
    end
    subgraph chunks["Chunks (limit 256, header 30)"]
        CA["Chunk A<br/>header + step1 + step2<br/>= 200"]
        CB["Chunk B<br/>header + step3 + step4<br/>= 160"]
    end
    U1 & U2 --> CA
    U3 & U4 --> CB
```

The header is what makes small chunks work. A chunk that just says *"Set to 0 to disable"* is
useless on its own, but `... > Technical Programming > Filter Alarm\nSet to 0 to disable`
embeds close to the question "how do I turn off the filter alarm?".

Token counting uses **MiniLM's own tokenizer** (`embeddings.count_tokens`), not a character
estimate, and `assert_fits` fails ingestion if any chunk is over the limit. Nothing is ever
silently truncated.

> **Tradeoff: structure-aware chunking vs. fixed-size windows.** The common tutorial approach,
> "split every 500 characters with 50 overlap", is 5 lines of code and works on any text. It
> also cuts procedures mid-step and separates table rows from their headers. Structure-aware
> chunking is a few hundred lines of document-specific regexes here, and it's the main reason answers
> come back complete. If your documents have no reliable structure, fixed windows + overlap are
> the pragmatic choice.

> **Tradeoff: a small embedding model.** MiniLM is ~80 MB, runs locally on CPU via ONNX, and is
> free. Its 256-token limit is what forces all this careful packing. Larger models (e.g.
> 8k-token, higher-dimensional API embeddings) would let chunks be lazier and usually retrieve
> better, at the cost of an API dependency, per-call fees, and sending your documents to a third
> party.

### Per-document strategies

| Type | Section boundaries | Unit | Notes |
|---|---|---|---|
| **Operating manual** | Headings matching `3. Installation`, `1) Use precautions`, `Technical/Barista Programming`, parameter pages | paragraph, list item, table row | PyMuPDF4LLM marks *any* bold text as a heading, so `classify_heading` whitelists the real section patterns and treats the rest as body text. A section that repeats on the next page (same heading path) is continued, not restarted. Table cells are labeled with their column (`Display: … \| Operating Procedure: …`) so a row still makes sense when it lands in a later chunk. |
| **Parts catalog** | One assembly per page (`COFFEE BOILER - MP`) | one part row: `item 0022 \| F.3.020 \| BRACKET GROUP MP` | Each chunk records `exact_terms`, the part numbers it contains, for exact matching at query time. |
| **Install guide** | Page | numbered callout or paragraph | Short and diagram-heavy; version-agnostic. |

### Repairing OCR'd part numbers

The v3.4 parts catalog's text layer is OCR output: `Ll003` instead of `L1003`, `M5Xl4` instead
of `M5X14`. A user searching for the real part number would never find it.

`ocr_cleanup.py` fixes this with a **vocabulary snap**:

```mermaid
flowchart LR
    A["Clean v3.8 catalog<br/>part numbers"] --> B["confusion_key()<br/>l/I/L→1, O/o→0, S→5<br/>drop spaces, _"]
    B --> V[("vocabulary<br/>key → real part #")]
    X["OCR'd token<br/>'l.1.005'"] --> K["confusion_key()<br/>'1.1.005'"]
    K --> V
    V -- "exactly one match" --> OK["'I.1.005'"]
    V -- "no / ambiguous match" --> FB["only unambiguous fixes<br/>(lowercase l→1, o→0)<br/>+ log it"]
```

Keys that map to two different real part numbers are dropped from the vocabulary, so a
correction is only ever made when there is exactly one candidate. The same `confusion_key` is
reused at **query time**, so a user typing `i.1.005` still finds `I.1.005`.

> **Tradeoff: conservative repair.** Snapping only on unique matches means some OCR errors
> survive (parts that only exist in v3.4). The alternative, fuzzy-matching to the nearest part
> number, would fix more, and would sometimes "fix" a correct number into the wrong part. In a
> parts catalog, a wrong part number is worse than a slightly misspelled one.

## Step 4: Embed and store

`store.replace_source_chunks` deletes every existing chunk for a file and then adds the new ones
in batches of 256. Chunk IDs are deterministic (`{file}:p{page}:{index}`).

> **Tradeoff: delete-then-add vs. upsert.** Upsert is atomic per chunk but leaves orphans: if a
> chunking change produces 40 chunks where there used to be 45, the last 5 linger forever and
> pollute search. Delete-then-add is clean, at the cost of a brief window where the file has no
> chunks. That's fine for an offline CLI.

Two safety nets:

- The collection's metadata records the embedding model name. Opening it with a different model
  **raises**, because query and document vectors from different models live in different spaces
  and similarity between them is meaningless. (`embeddings.py` is the single place the model is
  chosen, so ingestion and search can't drift apart.)
- Metadata is flattened for filtering: `version`, `version_agnostic`, `doc_type`, pages,
  `section`, and `exact_terms` (a list, so `$contains` matches whole part numbers:
  `F.3.020` never matches `F.3.020.01`).

Finally, the pipeline writes `part_numbers.json` (`confusion_key → part number`) next to the
vector store. Search loads it to recognize part numbers in questions.

← [1. Architecture](01-architecture.md) · Next: [3. Retrieval →](03-retrieval.md)
