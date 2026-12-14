# linea-pb-troubleshooter
A Demo App to showcase how to build a AI Troubleshooting Chatbot by using ingested manuals and documentation to use in RAG.

## Running locally

Requires Docker Desktop.

```bash
cp .env.example .env   # add your API keys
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

### Backend tests

```bash
cd backend
uv sync
uv run pytest
```

After changing backend dependencies in `pyproject.toml`, run `uv lock` and rebuild the image.
