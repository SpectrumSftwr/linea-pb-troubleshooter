"""Check that each suggested step is backed by the snippet it cites.

Two checks per step:
  1. Citation: it cites at least one source number that exists. Steps that don't are dropped,
     since nothing the user can look up supports them.
  2. Similarity: cosine similarity (same MiniLM model as retrieval) between the step and each
     source it cites; the best one is its score. Below settings.grounding_min_similarity the
     step is kept but flagged, because a paraphrase can legitimately score low.

Embedding similarity catches a step citing the wrong section or something the snippet never
mentions; it won't catch a step that reuses the snippet's words but changes its meaning.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass

import numpy as np

from src.agents.answer import AnswerStep
from src.config import settings
from src.retrieval.embeddings import get_embedding_function

Embed = Callable[[list[str]], Sequence[Sequence[float]]]


@dataclass
class GroundedStep:
    text: str
    sources: list[int]  # valid 1-based source numbers only
    similarity: float  # best cosine similarity to a cited source
    grounded: bool  # similarity >= threshold


@dataclass
class GroundingReport:
    steps: list[GroundedStep]
    dropped: int  # steps removed for citing no valid source

    @property
    def min_similarity(self) -> float | None:
        return min((s.similarity for s in self.steps), default=None)


def check_grounding(
    steps: list[AnswerStep],
    source_texts: list[str],
    threshold: float | None = None,
    embed: Embed | None = None,
) -> GroundingReport:
    threshold = settings.grounding_min_similarity if threshold is None else threshold
    embed = embed or get_embedding_function()

    cited: list[tuple[AnswerStep, list[int]]] = []
    for step in steps:
        valid = list(dict.fromkeys(n for n in step.sources if 1 <= n <= len(source_texts)))
        if valid and step.text.strip():
            cited.append((step, valid))
    if not cited:
        return GroundingReport(steps=[], dropped=len(steps))

    # One batch: every kept step, then every source
    vectors = _normalize(np.asarray(embed([s.text for s, _ in cited] + source_texts), dtype=float))
    step_vecs, source_vecs = vectors[: len(cited)], vectors[len(cited):]

    grounded = []
    for i, (step, sources) in enumerate(cited):
        similarity = float(max(step_vecs[i] @ source_vecs[n - 1] for n in sources))
        grounded.append(GroundedStep(
            text=step.text.strip(),
            sources=sources,
            similarity=round(similarity, 3),
            grounded=similarity >= threshold,
        ))
    return GroundingReport(steps=grounded, dropped=len(steps) - len(cited))


def _normalize(vectors: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    return vectors / np.where(norms == 0, 1, norms)
