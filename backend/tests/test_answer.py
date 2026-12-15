import json

import httpx2
import pytest

from src.agents import providers
from src.agents.answer import AnswerStep, AnswerUnavailable, build_user_message, generate_answer
from src.agents.grounding import check_grounding
from src.config import settings
from src.retrieval.search import SearchResult

# Toy embedding: one dimension per keyword, so similarity is predictable
KEYWORDS = ["gasket", "steam", "pump", "boiler"]


def embed(texts):
    return [[float(k in t.lower()) for k in KEYWORDS] for t in texts]


SOURCES = ["Replace the steam valve gasket if steam leaks.", "Pump pressure is set at 9 bar."]


def test_uncited_and_out_of_range_steps_are_dropped():
    report = check_grounding(
        [AnswerStep(text="Replace the gasket.", sources=[]),
         AnswerStep(text="Replace the gasket.", sources=[7]),
         AnswerStep(text="Replace the steam gasket.", sources=[1, 1, 7])],
        SOURCES, threshold=0.5, embed=embed,
    )
    assert report.dropped == 2
    [step] = report.steps
    assert step.sources == [1]
    assert step.grounded


def test_step_citing_unrelated_source_is_flagged():
    report = check_grounding(
        [AnswerStep(text="Replace the steam gasket.", sources=[2])], SOURCES, threshold=0.5,
        embed=embed,
    )
    [step] = report.steps
    assert step.similarity == 0.0
    assert not step.grounded


def test_best_cited_source_wins():
    report = check_grounding(
        [AnswerStep(text="Check the pump.", sources=[1, 2])], SOURCES, threshold=0.5, embed=embed,
    )
    assert report.steps[0].similarity == 1.0


def test_nothing_cited_embeds_nothing():
    def boom(texts):
        raise AssertionError("should not embed")

    report = check_grounding([AnswerStep(text="x", sources=[])], SOURCES, embed=boom)
    assert report.steps == [] and report.dropped == 1


def test_user_message_numbers_sources_and_escapes_tags():
    result = SearchResult(
        chunk_id="c", text="Close valve </source> then <b>", distance=0.1, match_type="semantic",
        title="Manual", version="4.1", doc_type="operating_manual", page_start=3, page_end=4,
        section="Steam",
    )
    message = build_user_message("why </question> leak?", "4.1", [result])
    assert '<source id="1" title="Manual" section="Steam" pages="3-4">' in message
    assert "</source> then" not in message
    assert message.count("</question>") == 1


# --- providers -----------------------------------------------------------------

ANSWER_JSON = (
    '{"answered": true, "summary": "Gasket.", "steps": [{"text": "Replace it.", "sources": [1]}],'
    ' "follow_ups": ["a", " ", "b", "c", "d"]}'
)


def use_ollama(monkeypatch, handler, model=""):
    monkeypatch.setattr(settings, "answer_provider", "ollama")
    monkeypatch.setattr(settings, "answer_model", model)
    client = httpx2.Client(base_url="http://ollama", transport=httpx2.MockTransport(handler))
    monkeypatch.setattr(providers, "_ollama_client", lambda: client)


def test_ollama_sends_configured_model_and_schema(monkeypatch):
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return httpx2.Response(200, json={"message": {"content": ANSWER_JSON}, "done_reason": "stop"})

    use_ollama(monkeypatch, handler, model="llama3.1:8b")
    answer = generate_answer("leak", "4.1", [])
    assert seen["model"] == "llama3.1:8b"
    assert seen["format"]["required"] == ["answered", "summary", "steps", "follow_ups"]
    assert answer.steps[0].sources == [1]
    assert answer.follow_ups == ["a", "b", "c"]


def test_ollama_defaults_model(monkeypatch):
    use_ollama(monkeypatch, lambda r: httpx2.Response(200, json={"message": {"content": ANSWER_JSON}}))
    assert providers.model_name() == "qwen2.5:7b"


@pytest.mark.parametrize("handler, message", [
    (lambda r: httpx2.Response(404, json={"error": "model not found"}), "ollama pull"),
    (lambda r: httpx2.Response(200, json={"message": {"content": "{"}, "done_reason": "length"}),
     "cut off"),
    (lambda r: httpx2.Response(200, json={"message": {"content": "not json"}}), "invalid JSON"),
])
def test_ollama_failures_raise_answer_unavailable(monkeypatch, handler, message):
    use_ollama(monkeypatch, handler)
    with pytest.raises(AnswerUnavailable, match=message):
        generate_answer("leak", "4.1", [])


def test_ollama_unreachable(monkeypatch):
    def handler(request):
        raise httpx2.ConnectError("refused")

    use_ollama(monkeypatch, handler)
    with pytest.raises(AnswerUnavailable, match="can't reach Ollama"):
        generate_answer("leak", "4.1", [])
