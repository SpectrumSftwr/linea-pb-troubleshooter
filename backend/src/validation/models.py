"""Data shapes shared by the validation steps.

    ChatRequest  -->  QueryDraft  --validator--> ... --validator-->  QueryDraft (question, version)
                                       └── any step can raise QueryRejected
"""

from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class QueryDraft:
    """A chat turn on its way through validation. Steps return a (possibly cleaned) draft."""

    message: str
    pending_query: str | None = None  # client-supplied, so validated like the message
    request_version: str | None = None  # version the frontend remembered from earlier turns
    # Filled in by the steps
    version: str | None = None
    question: str = ""  # the text that gets embedded and searched


@dataclass
class QueryRejected(Exception):
    """A step refused the query. `reply` is safe to show the user and never echoes the input."""

    code: str  # "empty" | "too_long" | "malformed" | "injection" | "needs_version" | "needs_question"
    reply: str
    suggestions: list[str] = field(default_factory=list)
    version: str | None = None  # kept when known, so the frontend still remembers it


class Validator(Protocol):
    """One validation step: return the draft to continue, raise QueryRejected to stop."""

    name: str

    def __call__(self, draft: QueryDraft) -> QueryDraft: ...
