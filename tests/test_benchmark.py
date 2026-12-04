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


@pytest.mark.parametrize("failing_stage, recorded_stage", [
    ("text_detection", "detection"), ("classification", "classification"), ("retrieval", "retrieval"),
])
def test_audit_failures_are_attributed(example, documents, settings, failing_stage, recorded_stage):
    fake = FakeServices()
    fake.fail = failing_stage
    trace = audit(example, "rag", fake, documents, settings)
    assert trace["error"] == {"stage": recorded_stage, "error_type": "RuntimeError"}
    assert trace["final"]["findings"] is None
    assert "sensitive" not in json.dumps(trace)
    assert trace["telemetry"]["measurements"]["model_calls"] >= 1


def test_dedup_failure_keeps_findings(example, documents, settings):
    fake = FakeServices()
    fake.fail = "deduplication"
    trace = audit(example, "all_definitions", fake, documents, settings)
    assert trace["deduplication"]["fallback"] == "model_error"
    assert trace["deduplication"]["error"]["stage"] == "deduplication"
    assert trace["final"]["failure"] is None
    assert trace["report"]["summary"]["total_findings"] == 1


def test_oracle_requires_manual_alignment_and_is_reference_informed(example, documents, settings):
    fake = FakeServices()
    shared = detect(example, fake, {})
    signature = element_fingerprint(shared["accepted"][0])
    skipped = audit(example, ORACLE, fake, documents, settings, shared_detection=shared, alignment={"other": []})
    assert skipped["diagnostic_skipped"] == "unaligned_detected_element"
    assert skipped["final"] is None
    traced = audit(example, ORACLE, fake, documents, settings, shared_detection=shared, alignment={signature: [PATTERN]})
    assert traced["elements"][0]["oracle"]
    assert traced["elements"][0]["legal_context"].count("Definition:") == 1
    assert not any(c[0] == "retrieval" for c in fake.calls)


def test_dry_run_constructs_no_live_services(capsys, monkeypatch):
    monkeypatch.setattr(benchmark, "_execute", lambda *a: pytest.fail("dry run contacted runner"))
    assert benchmark.main(["--dry-run"]) == 0
    assert json.loads(capsys.readouterr().out)["selected"] == sum(
        e.split == "development" and e.review_status == "reviewed" for e in load_dataset()
    )
    assert benchmark.main(["--dry-run", "--include-pending", "--modality", "image", "--limit", "1"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["selected"] == 1
    assert data["configuration"]["provisional"]
    assert data["configuration"]["screenshot_sha256"]


@pytest.mark.parametrize("extra", [
    [], ["--confirm-test", "--top-k", "2"], ["--confirm-test", "--query-mode", "evidence_only"],
    ["--confirm-test", "--oracle"],
])
def test_no_accidental_held_out_tuning(extra):
    with pytest.raises(SystemExit) as error:
        benchmark.main(["--dry-run", "--split", "test", *extra])
    assert error.value.code == 2


def test_budget_resume_and_end_to_end_coverage(tmp_path, example, monkeypatch):
    # Choose exactly one case through the normal CLI selection machinery.
    monkeypatch.setattr(benchmark, "load_dataset", lambda: [example.model_copy(update={"split": "development"})])
    args = benchmark._parser().parse_args([
        "--execute", "--include-pending", "--output", str(tmp_path / "run"), "--max-requests", "3",
    ])
    config, examples, alignment = benchmark._plan(args)
    first = benchmark._execute(args, config, examples, alignment, services_factory=FakeServices)
    assert first["stopped"] == "request_budget"
    assert first["checkpoints"] == 1
    scores = json.loads(Path(first["scores"]).read_text())
    assert scores["shared_detection"]["model_calls"] == 1
    assert scores["quality"]["final"]["approaches"]["rag"]["end_to_end_exact_category_success"]["value"] == 0
    old = (args.output / f"{example.example_id}-llm_only.json").read_bytes()
    args.resume = True
    args.max_requests = 10
    resumed = benchmark._execute(args, config, examples, alignment, services_factory=FakeServices)
    assert resumed["run_id"] == first["run_id"]
    assert resumed["checkpoints"] == 3
    assert (args.output / f"{example.example_id}-llm_only.json").read_bytes() == old
    scores = json.loads(Path(resumed["scores"]).read_text())
    assert scores["shared_detection"]["model_calls"] == 1
    assert scores["quality"]["final"]["approaches"]["rag"]["end_to_end_exact_category_success"]["value"] == 1
    assert scores["quality"]["raw"]["approaches"]["rag"]["overall"]["citations"]["canonical_clause_match"]["value"] == 0
    assert scores["retrieval_rag_only"]["element"]["scored"] == 0
    assert scores["retrieval_rag_only"]["example_coverage"]["at_k"]["1"]["recall"] == 1
    with pytest.raises(ValueError, match="configuration differs"):
        benchmark._execute(args, {**config, "top_k": 2}, examples, alignment, services_factory=FakeServices)


def test_live_adapter_budgeted_retries_and_usage(monkeypatch):
    import langchain_google_genai

    class MockChat:
        count = 0

        def __init__(self, **kwargs):
            assert kwargs["max_retries"] == 1
            assert 0 < kwargs["timeout"] <= 2

        def with_structured_output(self, schema, **kwargs):
            assert kwargs == {"include_raw": True}
            return self

        def invoke(self, prompt):
            self.count += 1
            return {
                "raw": SimpleNamespace(response_metadata={"model_name": "gemini-2.5-flash"},
                                       usage_metadata={"input_tokens": 9, "output_tokens": 1, "total_tokens": 10}),
                "parsed": {"mock": True} if self.count == 2 else None,
                "parsing_error": None if self.count == 2 else ValueError("bad schema"),
            }

    monkeypatch.setattr(langchain_google_genai, "ChatGoogleGenerativeAI", MockChat)
    budget = RequestBudget(2, 10, 2)
    monkeypatch.setattr(budget, "backoff", lambda attempt: None)
    telemetry = Telemetry({"gemini-2.5-flash": {"input": 1, "output": 2}})
    handler = LiveServices(budget, None, [], None)
    assert handler.generate("classification", object, "safe fixture", telemetry) == {"mock": True}
    assert budget.requests == 2
    measured = telemetry.snapshot()["measurements"]
    assert measured["model_calls"] == 2
    assert measured["retries"] == 1
    assert measured["input_tokens"] == 18
    assert measured["output_tokens"] == 2
    assert measured["estimated_cost_inr"] == pytest.approx(22 / 1_000_000)


def test_retrieval_diagnostics_only_score_aligned_elements(example, documents, settings):
    t = audit(example, "rag", FakeServices(), documents, settings)
    key = t["elements"][0]["fingerprint"]
    scores = benchmark._example_rankings([example], [t], {example.example_id: {key: [PATTERN]}}, 3)
    assert scores["element"]["scored"] == 1
    assert scores["element"]["mrr"] == 1
    assert scores["example_coverage"]["scored"] == 1


def test_validation_error_preserves_raw_stage_trace(example, documents, settings, monkeypatch):
    import validation.validator

    def fail_validation(*args):
        raise RuntimeError("private validation traceback")

    monkeypatch.setattr(validation.validator, "validate_classification", fail_validation)
    trace = audit(example, "llm_only", FakeServices(), documents, settings)
    assert trace["final"]["failure"]["stage"] == "classification_validation"
    assert trace["elements"][0]["raw_classification"]["matches"][0]["clause"] == "wrong citation"


def test_deadline_prevents_attempt_and_backoff(monkeypatch):
    from evaluation import benchmark_services as services

    now = 100.0
    monkeypatch.setattr(services, "monotonic", lambda: now)
    budget = RequestBudget(4, 2, 30)
    assert budget.reserve() == 2
    now = 101.9
    with pytest.raises(services.BudgetExhausted, match="execution_budget"):
        budget.backoff(1)
    now = 102
    with pytest.raises(services.BudgetExhausted, match="execution_budget"):
        budget.reserve()
    assert budget.requests == 1


def test_vector_lookup_uses_one_budgeted_query_embedding(documents, monkeypatch):
    from google import genai

    class Embeddings:
        def embed_content(self, *, model, contents, config):
            assert model == "gemini-embedding-001"
            assert contents == "Evidence: test query"
            assert config.task_type == "RETRIEVAL_QUERY"
            assert config.http_options.retry_options.attempts == 1
            return SimpleNamespace(
                embeddings=[SimpleNamespace(values=[0.1, 0.2])],
                usage_metadata=SimpleNamespace(prompt_token_count=4),
            )

    monkeypatch.setattr(genai, "Client", lambda **options: SimpleNamespace(models=Embeddings()))
    budget = RequestBudget(1, 10, 2)
    handler = LiveServices(budget, None, documents, None)

    class LocalStore:
        def similarity_search_by_vector_with_relevance_scores(self, vector, k):
            assert vector == [0.1, 0.2]
            assert k == 2
            return [(documents[0], 0.12), (documents[1], 0.23)]

    handler.store = LocalStore()
    telemetry = Telemetry({"gemini-embedding-001": {"input": 1}})
    assert handler.retrieve("Evidence: test query", 2, telemetry)[1][1] == .23
    measurement = telemetry.snapshot()["measurements"]
    assert measurement["model_calls"] == 0
    assert measurement["embedding_requests"] == 1
    assert measurement["embedding_input_tokens"] == 4
    assert measurement["estimated_cost_inr"] == 4 / 1_000_000


def test_reads_and_fingerprints_existing_canonical_chroma_index(tmp_path, documents):
    from chromadb.config import Settings
    from langchain_chroma import Chroma
    from evaluation.benchmark_services import COLLECTION, ExperimentMismatch

    local = Chroma(
        collection_name=COLLECTION, persist_directory=str(tmp_path),
        client_settings=Settings(anonymized_telemetry=False, chroma_otel_granularity="none",
                                 chroma_otel_collection_endpoint=""),
    )
    ids = [doc.metadata["pattern_id"] for doc in documents]
    local._collection.add(
        ids=ids, documents=[doc.page_content for doc in documents],
        metadatas=[doc.metadata for doc in documents],
        embeddings=[[1.0, float(index)] for index in range(len(ids))],
    )
    snapshots = []
    handler = LiveServices(RequestBudget(0, 10, 1), tmp_path, documents, snapshots.append)
    store = handler._open_index()
    assert store.similarity_search_by_vector_with_relevance_scores([1.0, 0.0], k=1)[0][0].metadata["pattern_id"] == ids[0]
    handler._open_index()
    assert snapshots[0] == snapshots[1]
    assert len(snapshots[0]["logical_index_sha256"]) == 64
    assert handler.budget.requests == 0
    local._collection.update(ids=[ids[0]], documents=["stale document"], embeddings=[[1.0, 0.0]])
    with pytest.raises(ExperimentMismatch, match="canonical corpus"):
        handler._open_index()


def test_failed_only_recovery_reuses_detection_and_preserves_source(tmp_path, example, monkeypatch):
    other = example.model_copy(update={"example_id": "T073", "text": example.text + " Other page."})
    monkeypatch.setattr(benchmark, "load_dataset", lambda: [example, other])
    common = ["--execute", "--include-pending", "--max-requests", "100"]
    source = tmp_path / "source"
    output = tmp_path / "recovery"

    class ObservedFake(FakeServices):
        def generate(self, stage, schema, prompt, telemetry):
            result = super().generate(stage, schema, prompt, telemetry)
            telemetry.attempts[-1].update(
                model="gemini-2.5-flash", reported_model="gemini-3.5-flash-lite", outcome="parsed",
            )
            return result

    class OriginalFake(ObservedFake):
        def generate(self, stage, schema, prompt, telemetry):
            if stage == "text_detection" and "Other page." in prompt:
                raise RuntimeError("simulated detector failure")
            if stage == "classification" and "ALLOWED CATEGORY IDS AND NAMES:" in prompt:
                raise RuntimeError("simulated classifier failure")
            return super().generate(stage, schema, prompt, telemetry)

    original = benchmark._parser().parse_args([*common, "--output", str(source)])
    config, examples, alignment = benchmark._plan(original)
    benchmark._execute(original, config, examples, alignment, services_factory=OriginalFake)
    before = {p.name: p.read_bytes() for p in source.glob("*.json")}
    args = benchmark._parser().parse_args([*common, "--output", str(output), "--recover-from", str(source)])
    source_data = benchmark.recovery_source(source, output, config, examples)
    assert source_data[-1]["failed_checkpoints"] == 4

    instances = []

    def factory(*args):
        instances.append(ObservedFake(*args))
        return instances[-1]

    result = benchmark._execute(args, config, examples, alignment, services_factory=factory, recovery=source_data)
    assert result["checkpoints"] == 6
    assert [row[0] for row in instances[0].calls].count("text_detection") == 1
    assert [row[0] for row in instances[0].calls].count("classification") == 4
    assert not (output / f"{example.example_id}-rag.json").exists()
    assert not (output / f"detection-{example.example_id}.json").exists()
    assert (output / f"detection-{other.example_id}.json").exists()
    assert {p.name: p.read_bytes() for p in source.glob("*.json")} == before
    assert json.loads((output / "run.json").read_text())["recovery"]["expected_reported_models"]["classification"] == "gemini-3.5-flash-lite"

    args.resume = True
    benchmark._execute(args, config, examples, alignment, services_factory=factory, recovery=source_data)
    assert not instances[-1].calls
    with pytest.raises(ValueError, match="incompatible"):
        benchmark.recovery_source(source, output, {**config, "top_k": 2}, examples)


@pytest.mark.parametrize("reported", ["gemini-2.5-flash", None])
def test_recovery_refuses_other_or_unavailable_provider_model(reported, monkeypatch):
    import langchain_google_genai
    from evaluation.benchmark_services import ExperimentMismatch

    class Chat:
        def __init__(self, **kwargs):
            pass

        def with_structured_output(self, schema, *, include_raw):
            return self

        def invoke(self, prompt):
            return {"raw": SimpleNamespace(response_metadata={"model_name": reported}),
                    "parsed": {"result": True}, "parsing_error": None}

    monkeypatch.setattr(langchain_google_genai, "ChatGoogleGenerativeAI", Chat)
    budget = RequestBudget(3, 10, 1)
    live = LiveServices(budget, None, [], None)
    live.expected_reported_models["classification"] = "gemini-3.5-flash-lite"
    trace = Telemetry({})
    with pytest.raises(ExperimentMismatch, match="provider model"):
        live.generate("classification", object, "fixture", trace)
    assert budget.requests == 1
    assert trace.attempts[0]["reported_model"] == reported
