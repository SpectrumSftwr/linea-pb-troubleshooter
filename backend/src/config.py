from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "Linea PB Troubleshooter"
    # Comma-separated list, e.g. "http://localhost:5173,https://demo.example.com"
    cors_origins: str = "http://localhost:5173"

    # Ingestion / retrieval (paths relative to backend/, which is /app in the container)
    manuals_dir: Path = Path("data/manuals")
    chroma_dir: Path = Path("data/vectorstore")
    collection_name: str = "linea_pb_manuals"
    embedding_model: str = "all-MiniLM-L6-v2"
    # MiniLM's hard input limit; every chunk's header + text must fit (checked at ingestion)
    embedding_max_tokens: int = 256
    # Chat queries longer than this are rejected before tokenizing (see src/validation)
    query_max_chars: int = 500

    # Answer generation (src/agents/providers.py). "ollama" runs a local model for free;
    # "anthropic" uses the Claude API and reads ANTHROPIC_API_KEY from the env.
    answer_provider: Literal["ollama", "anthropic"] = "ollama"
    # Any model the provider serves (e.g. "llama3.1:8b"); empty = the provider's default
    answer_model: str = ""
    answer_timeout: float = 120.0
    answer_effort: str = "medium"  # anthropic only
    ollama_url: str = "http://localhost:11434"
    ollama_num_ctx: int = 8192  # context window; Ollama's default can be too small for 5 chunks
    # Cosine similarity (MiniLM) between a step and its cited snippet below which the step is
    # flagged as weakly grounded. Uncalibrated starting point; tune it against the ratings.
    grounding_min_similarity: float = 0.35
    # Answer log + 1-5 ratings, JSONL (git-ignored)
    feedback_dir: Path = Path("data/feedback")

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


settings = Settings()
