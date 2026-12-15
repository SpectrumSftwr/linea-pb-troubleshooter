"""LLM backends for answer generation, picked by settings.answer_provider.

Each provider takes (system prompt, user message, JSON schema) and returns the model's JSON
text, or raises AnswerUnavailable. Prompting and parsing stay in answer.py, so switching
provider or model is a config change only:

    ANSWER_PROVIDER=ollama     ANSWER_MODEL=qwen2.5:14b         (any model `ollama list` shows)
    ANSWER_PROVIDER=anthropic  ANSWER_MODEL=claude-opus-5-5     (needs ANTHROPIC_API_KEY)
"""

from collections.abc import Callable
from functools import cache
from typing import Any

import anthropic
import httpx2

from src.config import settings

Complete = Callable[[str, str, dict[str, Any]], str]

DEFAULT_MODELS = {
    "ollama": "qwen2.5:7b",
    "anthropic": "claude-opus-5-5",
}


class AnswerUnavailable(Exception):
    """No usable answer (unreachable, error, refusal, truncated); callers fall back to snippets."""


def model_name() -> str:
    return settings.answer_model or DEFAULT_MODELS[settings.answer_provider]


# --- Ollama (local) --------------------------------------------------------------

@cache
def _ollama_client() -> httpx2.Client:
    # Local generation on CPU/Metal can take a while for long answers
    return httpx2.Client(base_url=settings.ollama_url, timeout=settings.answer_timeout)


def ollama_complete(system: str, user: str, schema: dict[str, Any]) -> str:
    model = model_name()
    try:
        res = _ollama_client().post("/api/chat", json={
            "model": model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "stream": False,
            "format": schema,  # constrains decoding to the schema
            # Low temperature keeps small models close to the excerpts; num_ctx must fit
            # the prompt (5 chunks of <=256 tokens + instructions) plus the answer
            "options": {"temperature": 0.1, "num_ctx": settings.ollama_num_ctx},
        })
    except httpx2.TimeoutException as e:
        raise AnswerUnavailable(f"Ollama timed out after {settings.answer_timeout}s") from e
    except httpx2.TransportError as e:
        raise AnswerUnavailable(
            f"can't reach Ollama at {settings.ollama_url} (is `ollama serve` running?)"
        ) from e

    if res.status_code == 404:
        raise AnswerUnavailable(f"Ollama model {model!r} not found; run `ollama pull {model}`")
    if res.is_error:
        raise AnswerUnavailable(f"Ollama error {res.status_code}: {res.text[:200]}")
    body = res.json()
    if body.get("done_reason") == "length":
        raise AnswerUnavailable("Ollama output cut off (raise OLLAMA_NUM_CTX)")
    return str(body.get("message", {}).get("content", ""))


# --- Anthropic (Claude API) ------------------------------------------------------

@cache
def _anthropic_client() -> anthropic.Anthropic:
    return anthropic.Anthropic(timeout=settings.answer_timeout, max_retries=2)


def anthropic_complete(system: str, user: str, schema: dict[str, Any]) -> str:
    try:
        response = _anthropic_client().beta.messages.create(
            model=model_name(),
            max_tokens=16000,
            system=system,
            messages=[{"role": "user", "content": user}],
            output_config={
                "effort": settings.answer_effort,
                "format": {"type": "json_schema", "schema": schema},
            },
            # On a safety-classifier decline, the API retries on a fallback model in the same call
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
    except anthropic.RateLimitError as e:
        raise AnswerUnavailable("rate limited") from e
    except anthropic.APIStatusError as e:
        raise AnswerUnavailable(f"API error {e.status_code}") from e
    except anthropic.APIConnectionError as e:
        raise AnswerUnavailable("connection error") from e
    except anthropic.AnthropicError as e:  # e.g. no API key configured
        raise AnswerUnavailable(type(e).__name__) from e

    if response.stop_reason != "end_turn":
        # "refusal" (whole fallback chain declined) or "max_tokens" (JSON cut off)
        raise AnswerUnavailable(f"stop_reason={response.stop_reason}")
    return next((b.text for b in response.content if b.type == "text"), "")


PROVIDERS: dict[str, Complete] = {
    "ollama": ollama_complete,
    "anthropic": anthropic_complete,
}
