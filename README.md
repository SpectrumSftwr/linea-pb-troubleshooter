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

### Backend tests

```bash
cd backend
uv sync
uv run pytest
```

After changing backend dependencies in `pyproject.toml`, run `uv lock` and rebuild the image.
