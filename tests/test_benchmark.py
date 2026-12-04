"""Small mocked benchmarks. The provider and Chroma paths are never called live."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from evaluation import benchmark
from evaluation.benchmark_pipeline import ORACLE, audit, detect, element_fingerprint
from evaluation.benchmark_services import LiveServices, RequestBudget, Telemetry
from evaluation.dataset import load_dataset
from legal.knowledge_base import create_legal_documents, load_patterns

PATTERN = "false_urgency"
EXAMPLE_ID = "T072"


@pytest.fixture
def example():
    return next(e for e in load_dataset() if e.example_id == EXAMPLE_ID)


@pytest.fixture
def image_example():
    return next(e for e in load_dataset() if e.example_id == "I012")


@pytest.fixture
def documents():
    return create_legal_documents(load_patterns())


@pytest.fixture
def settings():
    return {"pricing": {}, "query_mode": "evidence_plus_explanation", "top_k": 3}


class FakeServices:
    def __init__(self, budget=None, *_):
        self.budget = budget or RequestBudget(100, 100, 10)
        self.calls = []
        self.fail = None

    def generate(self, stage, schema, prompt, telemetry):
        self.budget.reserve()
        telemetry.attempts.append({"kind": "chat", "attempt": 1, "stage": stage})
        self.calls.append((stage, prompt))
        if self.fail == stage:
            raise RuntimeError("sensitive error text")
        if stage.endswith("_detection"):
            element = dict(evidence="Launch price ends in 04:32.", element_type="urgency_claim",
                           explanation="A short timer is visible.")
            if stage == "image_detection":
                element.update(evidence="Only 2 hill-view rooms left tonight", evidence_type="textual", source_screen=1)
            return schema.model_validate({"elements": [element]})
        if stage == "deduplication":
            return schema.model_validate({"groups": [{"finding_ids": ["F001"]}]})
        return schema.model_validate({"matches": [{
            "pattern_id": PATTERN, "pattern_name": "Uncorrected name", "clause": "wrong citation",
            "reasoning": "A visible countdown.", "evidence_status": "supported",
            "confidence": "high", "missing_evidence": [],
        }]})

    def retrieve(self, query, k, telemetry):
        self.budget.reserve()
        telemetry.attempts.append({"kind": "embedding", "attempt": 1, "stage": "retrieval"})
        self.calls.append(("retrieval", query, k))
        if self.fail == "retrieval":
            raise RuntimeError("sensitive retrieval message")
        return [(create_legal_documents(load_patterns())[0], 0.23)]


def test_controlled_contexts_shared_detection(example, documents, settings):
    fake = FakeServices()
    shared = detect(example, fake, {})
    settings["top_k"] = 1
    settings["query_mode"] = "evidence_only"
    expected_ids = [doc.metadata["pattern_id"] for doc in documents]
    for approach in benchmark.APPROACHES:
        trace = audit(example, approach, fake, documents, settings, shared_detection=shared)
        assert trace["error"] is None
        assert trace["detection"] == shared
        assert trace["raw"]["findings"][0]["clause"] == "wrong citation"
        assert trace["final"]["findings"][0]["clause"] == "Annexure 1, Item 1"
        assert trace["findings_before_deduplication"] == trace["findings_after_deduplication"]
        assert trace["telemetry"]["measurements"]["latency_ms"] is None
        assert trace["final"]["measurements"]["model_calls"] == 2
        element = trace["elements"][0]
        context = element["legal_context"]
        prompt = next(p for stage, *rest in reversed(fake.calls) if stage == "classification" for p in rest)
        assert context in prompt
        assert example.text in prompt
        assert example.expected_findings[0].label_reasoning not in prompt
        if approach == "llm_only":
            assert "Definition:" not in context and "Legal reference:" not in context
            assert [line.split(": ")[0] for line in context.splitlines()] == expected_ids
        elif approach == "all_definitions":
            assert context.count("Definition:") == 13
        else:
            assert context.count("Definition:") == 1
            assert element["retrieval"]["ranking"] == [{"pattern_id": PATTERN, "score": .23}]
            assert element["retrieval"]["query"] == "Evidence: Launch price ends in 04:32."
        if approach != "rag":
            assert not any(call[0] == "retrieval" for call in fake.calls)
    assert [x[0] for x in fake.calls].count("text_detection") == 1
    assert next(c for c in fake.calls if c[0] == "retrieval")[-1] == 1


def test_image_trace_has_no_base64_and_preserves_raw_status(image_example, documents, settings):
    fake = FakeServices()
    trace = audit(image_example, "all_definitions", fake, documents, settings)
    assert "data:image/" not in json.dumps(trace)
    assert trace["raw"]["findings"][0]["evidence_status"] == "supported"
    assert trace["final"]["findings"][0]["evidence_status"] == "requires_verification"
    assert trace["final"]["findings"][0]["evidence"][0]["source_screen"] == 1
    assert trace["final"]["measurements"]["model_calls"] == 3
    assert trace["final"]["measurements"]["latency_ms"] > 0
    assert trace["final"]["measurements"]["input_tokens"] is None
    assert trace["final"]["measurements"]["estimated_cost_inr"] is None


@pytest.mark.parametrize("legacy", [False, True])
def test_image_benchmark_shared_detection_accepts_current_and_legacy_context(
    image_example, documents, settings, legacy,
):
    class ContextServices(FakeServices):
        def generate(self, stage, schema, prompt, telemetry):
            result = super().generate(stage, schema, prompt, telemetry)
            payload = result.model_dump()
            if stage == "image_detection":
                payload["screen_context"] = [{"source_screen": 1, "observations": [
                    {"evidence_type": "textual", "evidence": "Room price INR 4,000"},
                ]}]
            elif stage == "classification":
                assert ("S1.1 (textual): Room price INR 4,000" in prompt) != legacy
                payload["matches"][0]["supporting_observation_ids"] = ["S1.1"]
            return schema.model_validate(payload)

    fake = ContextServices()
    shared = detect(image_example, fake, {})
    assert shared["accepted_screen_context"][0]["source_screen"] == 1
    if legacy:
        for key in ("detected_screen_context", "accepted_screen_context", "rejected_screen_context"):
            del shared[key]
    trace = audit(image_example, "all_definitions", fake, documents, settings, shared_detection=shared)
    assert trace["error"] is None
    evidence = trace["report"]["findings"][0]["evidence"]
    assert len(evidence) == (1 if legacy else 2)
    assert [call[0] for call in fake.calls] == ["image_detection", "classification", "deduplication"]


