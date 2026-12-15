from pathlib import Path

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

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


settings = Settings()
