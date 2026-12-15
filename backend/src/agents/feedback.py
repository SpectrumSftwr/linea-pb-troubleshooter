"""Append-only JSONL logs for evaluating answers later.

    answers.jsonl   one record per generated answer: question, version, chunks, steps + scores
    ratings.jsonl   one record per 1-5 survey response, joined to answers on answer_id

A user can re-rate; the latest rating for an answer_id wins.
"""

import json
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.config import settings

_lock = threading.Lock()  # FastAPI runs sync endpoints in a thread pool


def _append(filename: str, record: dict[str, Any]) -> None:
    path: Path = settings.feedback_dir / filename
    line = json.dumps({"ts": datetime.now(UTC).isoformat(), **record}, ensure_ascii=False)
    with _lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")


def log_answer(record: dict[str, Any]) -> None:
    _append("answers.jsonl", record)


def log_rating(answer_id: str, rating: int) -> None:
    _append("ratings.jsonl", {"answer_id": answer_id, "rating": rating})
