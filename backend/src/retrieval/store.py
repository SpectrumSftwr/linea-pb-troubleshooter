"""Chroma access: the only module that talks to chromadb directly.

Persistent client on disk at settings.chroma_dir (backend/data/vectorstore, git-ignored),
one collection with cosine distance.
"""

import json
from functools import cache
from typing import Any

import chromadb
from chromadb.api import ClientAPI
from chromadb.api.models.Collection import Collection

from src.config import settings
from src.ingestion.models import Chunk
from src.retrieval.embeddings import get_embedding_function

_BATCH_SIZE = 256
# Canonical part numbers across all catalogs, used to recognize exact terms in queries
PART_NUMBER_INDEX = "part_numbers.json"


@cache
def _client() -> ClientAPI:
    settings.chroma_dir.mkdir(parents=True, exist_ok=True)
    return chromadb.PersistentClient(path=str(settings.chroma_dir))


def get_collection() -> Collection:
    """Open (or create) the collection with the shared embedding function and cosine space.

    Collection metadata records the embedding model name; opening it with a different
    model raises, so stale vectors are never mixed with new ones.
    """
    collection = _client().get_or_create_collection(
        settings.collection_name,
        embedding_function=get_embedding_function(),
        metadata={"hnsw:space": "cosine", "embedding_model": settings.embedding_model},
    )
    stored_model = (collection.metadata or {}).get("embedding_model")
    if stored_model != settings.embedding_model:
        raise RuntimeError(
            f"Collection was built with {stored_model!r}, config says "
            f"{settings.embedding_model!r}. Re-run ingestion with --rebuild."
        )
    return collection


def replace_source_chunks(filename: str, chunks: list[Chunk]) -> None:
    """Delete existing chunks for this source file, then add the new ones in batches.

    Delete-then-add (not upsert) so chunks that disappear after a chunking change don't linger.
    """
    collection = get_collection()
    collection.delete(where={"filename": filename})
    for start in range(0, len(chunks), _BATCH_SIZE):
        batch = chunks[start : start + _BATCH_SIZE]
        collection.add(
            ids=[c.id for c in batch],
            documents=[c.embedding_text for c in batch],
            metadatas=[c.to_metadata() for c in batch],
        )


def stored_file_hash(filename: str) -> str | None:
    """The file_hash recorded on this file's chunks, or None if it was never ingested."""
    result = get_collection().get(where={"filename": filename}, limit=1, include=["metadatas"])
    metadatas = result["metadatas"] or []
    return str(metadatas[0]["file_hash"]) if metadatas else None


def reset_collection() -> None:
    """Drop and recreate the collection (used by --rebuild)."""
    if settings.collection_name in [c.name for c in _client().list_collections()]:
        _client().delete_collection(settings.collection_name)
    get_collection()


def query_chunks(
    query_embedding: list[float],
    k: int,
    where: dict[str, Any],
) -> dict[str, Any]:
    """Thin wrapper over collection.query; filter logic lives in retrieval/search.py."""
    return dict(get_collection().query(
        query_embeddings=[query_embedding],
        n_results=k,
        where=where,
        include=["documents", "metadatas", "distances"],
    ))


def save_part_number_index(vocabulary: dict[str, str]) -> None:
    """Persist {confusion_key: part_number} next to the vector store."""
    settings.chroma_dir.mkdir(parents=True, exist_ok=True)
    (settings.chroma_dir / PART_NUMBER_INDEX).write_text(json.dumps(vocabulary, indent=1, sort_keys=True))


def load_part_number_index() -> dict[str, str]:
    """{confusion_key: part_number}; empty if ingestion hasn't run yet."""
    path = settings.chroma_dir / PART_NUMBER_INDEX
    return json.loads(path.read_text()) if path.exists() else {}
