# linea-pb-troubleshooter
A Demo App to showcase how to build a AI Troubleshooting Chatbot by using ingested manuals and documentation to use in RAG.

**Learning how it works?** [`docs/`](docs/README.md) is a guided tour of how this chatbot is
built: architecture diagrams, each stage of the RAG pipeline, and the tradeoffs behind every
major decision.

## Running locally

Requires Docker Desktop.

```bash
cp .env.example .env   # then pick an answer model, see below
docker compose up --build
```

- Frontend (React + Vite): http://localhost:5173
- Backend (FastAPI): http://localhost:8000 · API docs at http://localhost:8000/docs

Source in `backend/src` and `frontend/` is mounted into the containers, so edits hot-reload.

### Ingesting the manuals

PDFs in `backend/data/manuals` are parsed, chunked and embedded into a local Chroma store at
`backend/data/vectorstore` (git-ignored). Run it after adding or changing a PDF; unchanged
files are skipped. New PDFs must be registered in `backend/src/ingestion/sources.py`.

```bash
docker compose exec backend python -m src.ingestion.pipeline            # incremental
docker compose exec backend python -m src.ingestion.pipeline --rebuild  # from scratch
```

Then try `POST /api/search` from http://localhost:8000/docs. A `version` (e.g. `4.1`) is required.

### Answer model: self-hosted or Anthropic API

Search finds the relevant manual sections; an LLM then writes them up as a fix, citing a section
for every step. Answers only use those sections. Choose who runs the LLM:

| | Self-hosted (Ollama) | Anthropic API (Claude) |
|---|---|---|
| Cost | Free | Pay per request ([pricing](https://www.anthropic.com/pricing)) |
| Setup | Install Ollama, download a model (5-10 GB) | API key |
| Privacy | Questions never leave your machine | Questions and manual excerpts are sent to Anthropic |
| Answer quality | Good with 7-14B models; may cite less precisely | Best |
| Speed | Depends on your hardware and model size | Doesn't depend on your hardware |

Without a working model, chat still runs and shows the matched manual sections instead of a
written fix.

#### Option 1: Self-hosted with Ollama (default)

1. Install and start Ollama on the machine running Docker (not inside a container, so it can use
   the GPU):

   ```bash
   brew install ollama      # macOS; Linux/Windows installers at https://ollama.com/download
   ollama serve             # leave running; or open the Ollama app instead
   ```

2. Download a model. Any model from the [Ollama library](https://ollama.com/library) works;
   these are good starting points:

   ```bash
   ollama pull qwen2.5:7b    # ~5 GB, fast, needs ~8 GB RAM (the default)
   ollama pull qwen2.5:14b   # ~9 GB, better citations, needs ~16 GB RAM
   ```

3. Set it in `.env`:

   ```bash
   ANSWER_PROVIDER=ollama
   ANSWER_MODEL=qwen2.5:14b   # any name `ollama list` shows; empty = qwen2.5:7b
   ```

4. Start (or recreate) the backend so it picks up `.env`:

   ```bash
   docker compose up -d --build backend
   ```

To switch models later, `ollama pull` the new one, change `ANSWER_MODEL`, and repeat step 4.
To use an Ollama server on another machine, set `OLLAMA_URL=http://<host>:11434` in `.env` and
start that server with `OLLAMA_HOST=0.0.0.0 ollama serve` so it accepts outside connections.

#### Option 2: Anthropic API

1. Create an API key in the [Claude Console](https://platform.claude.com/)
   and add billing credit.
2. Set it in `.env`:

   ```bash
   ANSWER_PROVIDER=anthropic
   ANTHROPIC_API_KEY=sk-ant-...
   ANSWER_MODEL=claude-opus-5-5   # optional, this is the default
   ```

3. Recreate the backend: `docker compose up -d --build backend`.

`.env` is git-ignored; never commit your key.

#### Checking it works

Ask a question in the chat. A working setup replies with numbered steps, `[n]` citation links and
a "Did this help?" rating. If you only get "I couldn't write up a fix right now", the backend
log says why:

```bash
docker compose logs backend | grep "answer generation failed"
```

| Log message | Fix |
|---|---|
| `can't reach Ollama at ...` | Start `ollama serve`; check `OLLAMA_URL` |
| `Ollama model '...' not found` | `ollama pull <model>`, or fix `ANSWER_MODEL` |
| `Ollama timed out` | Use a smaller model, or raise `ANSWER_TIMEOUT` (seconds) in `.env` |
| `AuthenticationError` / `API error 401` | Check `ANTHROPIC_API_KEY` |
| `API error 400` | Usually no credit left; add credit in the Claude Console |
| `rate limited` | Wait a minute, or raise your Console usage limits |

`docker compose restart` does not re-read `.env`; use `docker compose up -d backend`.

Each answer and its 1-5 rating are logged to `backend/data/feedback/` together with the provider
and model that wrote it, so you can compare models on real questions.

### Backend tests

Requires [uv](https://docs.astral.sh/uv/) (`brew install uv`).

```bash
cd backend
uv sync
uv run pytest
```

After changing backend dependencies in `pyproject.toml`, run `uv lock` and rebuild the image.
