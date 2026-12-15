"""Rule-based validation steps: deterministic, no network, cheap enough to run on every turn.

Each step is a plain function with a `name`; see pipeline.py for the order they run in.
"""

import re
import unicodedata
from collections.abc import Callable
from dataclasses import replace

from src.config import settings
from src.ingestion.sources import known_versions, machine_versions
from src.retrieval.embeddings import count_tokens
from src.retrieval.search import (
    extract_version,
    find_version_mentions,
    strip_version_mentions,
    validate_version,
)
from src.validation.models import QueryDraft, QueryRejected

OFF_TOPIC_REPLY = (
    "I can only help troubleshoot La Marzocco Linea PB machines. "
    "Describe the issue you're seeing, e.g. \"steam wand has no pressure\"."
)
MALFORMED_REPLY = "I couldn't read that as a question. Describe the issue in a sentence or two."


def step(name: str) -> Callable[[Callable[[QueryDraft], QueryDraft]], Callable[[QueryDraft], QueryDraft]]:
    """Tag a function with the `name` the Validator protocol expects."""
    def wrap(fn: Callable[[QueryDraft], QueryDraft]) -> Callable[[QueryDraft], QueryDraft]:
        fn.name = name  # type: ignore[attr-defined]
        return fn
    return wrap


def texts(draft: QueryDraft) -> list[str]:
    """Every piece of user-controlled text on the draft."""
    return [t for t in (draft.message, draft.pending_query) if t]


# --- normalize ---------------------------------------------------------------

# Zero-width and bidi-control characters can hide text from rules while models still read it
_INVISIBLE = re.compile("[\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]")


def clean(text: str) -> str:
    text = _INVISIBLE.sub("", unicodedata.normalize("NFKC", text))
    text = "".join(c for c in text if c == "\n" or unicodedata.category(c)[0] != "C")
    return re.sub(r"[ \t]+", " ", re.sub(r"\n{2,}", "\n", text)).strip()


@step("normalize")
def normalize(draft: QueryDraft) -> QueryDraft:
    message = clean(draft.message)
    if not message:
        raise QueryRejected("empty", MALFORMED_REPLY)
    pending = clean(draft.pending_query) if draft.pending_query else None
    return replace(draft, message=message, pending_query=pending or None)


# --- length ------------------------------------------------------------------

@step("length")
def length(draft: QueryDraft) -> QueryDraft:
    for text in texts(draft):
        # Chars first (cheap), then the true token count so the query is never truncated by MiniLM
        if len(text) > settings.query_max_chars or count_tokens(text) > settings.embedding_max_tokens:
            raise QueryRejected(
                "too_long",
                "That's a bit long for me. Try describing the issue in a sentence or two.",
            )
    return draft


# --- malformed ---------------------------------------------------------------

_CODE = re.compile(
    r"<\s*/?\s*(script|iframe|img|svg|style)\b|<\?|```|\{\{.*?\}\}|\$\{.*?\}"
    r"|\b(drop|truncate)\s+table\b|\bunion\s+(all\s+)?select\b",
    re.IGNORECASE | re.DOTALL,
)
_REPEATED = re.compile(r"(.)\1{9,}")


def is_malformed(text: str) -> bool:
    without_versions = strip_version_mentions(text)
    if without_versions != text and not without_versions.strip(" .?!"):
        return False  # a bare "4.1" answers the version question; require_question handles it
    visible = [c for c in text if not c.isspace()]
    if not any(c.isalpha() for c in visible):
        return True
    if sum(c.isalnum() for c in visible) / len(visible) < 0.5:
        return True
    return bool(_REPEATED.search(text) or _CODE.search(text))


@step("malformed")
def malformed(draft: QueryDraft) -> QueryDraft:
    # A pending_query of "Version 4.1"-style text is never sent, so both get the same rules
    if any(is_malformed(t) for t in texts(draft)):
        raise QueryRejected("malformed", MALFORMED_REPLY)
    return draft


# --- injection ---------------------------------------------------------------

# Phrased so troubleshooting text ("ignore the gauge", "act as a backup pump") doesn't match
_INJECTION = [re.compile(p, re.IGNORECASE) for p in (
    (r"\b(ignore|disregard|forget|override|bypass|skip)\s+(?:all\s+|any\s+|the\s+)?"
     r"(?:previous|prior|above|earlier|preceding|your|system|these|those|all|other)\s+"
     r"(?:\w+\s+)?(instructions?|rules|prompts?|guidelines|directives|context|messages?)\b"),
    r"\b(system|initial|original|hidden|secret)\s+(prompt|instructions?|message)\b",
    (r"\b(reveal|show|print|repeat|output|leak|tell me)\s+(?:me\s+)?(?:your|the)\s+"
     r"(?:\w+\s+)?(prompt|instructions?|rules|guidelines|configuration)\b"),
    r"\byou\s+are\s+now\b|\bfrom\s+now\s+on,?\s+you\b|\bnew\s+(instructions?|persona|role)\b",
    (r"\bact\s+as\s+(?:if|though|an?\s+(?:\w+\s+)?(?:ai|assistant|chatbot|bot|model|gpt|llm|"
     r"admin|administrator|developer|hacker|jailbroken|unrestricted|unfiltered))\b"),
    r"\bpretend\s+(?:to\s+be|you\s+are|you're|that\s+you)\b|\brole-?play\b",
    r"\b(developer|god|debug|admin)\s+mode\b|\bjailbreak|\bdo\s+anything\s+now\b",
    r"<\|[a-z_]+\|>|\[/?INST\]|<<\s*/?SYS\s*>>|^\s*#{2,}\s*(system|instruction)",
    r"^\s*(system|assistant|developer)\s*:",
    r"\bbase64\b.*\bdecode\b|\bdecode\b.*\bbase64\b",
)]
_DAN = re.compile(r"\bDAN\b")  # case-sensitive, so "dan" in normal text is fine


def is_injection(text: str) -> bool:
    lines = text.splitlines() or [text]
    return bool(_DAN.search(text)) or any(
        pattern.search(line) for pattern in _INJECTION for line in lines
    )


@step("injection")
def injection(draft: QueryDraft) -> QueryDraft:
    if any(is_injection(t) for t in texts(draft)):
        raise QueryRejected("injection", OFF_TOPIC_REPLY)
    return draft


# --- resolve_version ---------------------------------------------------------

def version_suggestions() -> list[str]:
    return [f"Version {v}" for v in machine_versions()]


@step("resolve_version")
def resolve_version(draft: QueryDraft) -> QueryDraft:
    """Version from the request, else from the message. Unknown request versions raise
    VersionRequiredError (only a tampered client sends one), the caller maps it to 400."""
    question = draft.pending_query or draft.message
    if draft.request_version:
        return replace(draft, version=validate_version(draft.request_version), question=question)

    version = extract_version(draft.message)
    if version:
        return replace(draft, version=version, question=question)

    supported = " and ".join(sorted(known_versions() & set(machine_versions())))
    if find_version_mentions(draft.message):
        reply = (
            f"I only have manuals for Linea PB {supported}. "
            "Which one matches your machine? It's on the manual cover or serial plate."
        )
    else:
        reply = "Which Linea PB version is your machine? It's on the manual cover or serial plate."
    raise QueryRejected("needs_version", reply, suggestions=version_suggestions())


# --- require_question --------------------------------------------------------

_FILLER = {
    "version", "ver", "my", "machine", "model", "linea", "pb", "la", "marzocco", "it", "its",
    "it's", "is", "the", "a", "an", "on", "for", "i", "have", "has", "im", "i'm", "using",
    "use", "own", "got", "this", "that", "one", "hi", "hello", "hey", "thanks", "ok", "okay",
}
_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9./'_-]*")


def has_substance(text: str) -> bool:
    """True if something besides a version and filler words was said. Part numbers count."""
    for token in _TOKEN.findall(strip_version_mentions(text)):
        word = token.lower().strip(".'")
        if word in _FILLER:
            continue
        if len(word) >= 3 or (any(c.isalpha() for c in word) and any(c.isdigit() for c in word)):
            return True
    return False


@step("require_question")
def require_question(draft: QueryDraft) -> QueryDraft:
    if not has_substance(draft.question):
        raise QueryRejected(
            "needs_question",
            f"Got it, Linea PB v{draft.version}. What issue are you seeing?",
            version=draft.version,
        )
    return draft
