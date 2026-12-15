"""Run a query through the validation steps before anything is embedded.

To add a check (e.g. an LLM classifier), write a Validator (models.py) and add it to
DEFAULT_VALIDATORS, or pass a custom list to validate_query.
"""

import logging
from collections.abc import Sequence

from src.validation.models import QueryDraft, QueryRejected, Validator
from src.validation.rules import (
    injection,
    length,
    malformed,
    normalize,
    require_question,
    resolve_version,
)

logger = logging.getLogger(__name__)

# Text hygiene first (so later rules see cleaned text), then what's needed to answer
TEXT_VALIDATORS: list[Validator] = [normalize, length, malformed, injection]
DEFAULT_VALIDATORS: list[Validator] = [*TEXT_VALIDATORS, resolve_version, require_question]


def validate_query(
    draft: QueryDraft, validators: Sequence[Validator] = DEFAULT_VALIDATORS
) -> QueryDraft:
    """Return the validated draft (question + version set), or raise QueryRejected."""
    for validator in validators:
        try:
            draft = validator(draft)
        except QueryRejected as e:
            # Log the reason, never the text: it may be an attack or personal info
            logger.info(
                "query rejected by %s: %s (%d chars)", validator.name, e.code, len(draft.message)
            )
            raise
    return draft
