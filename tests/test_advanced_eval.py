import hashlib
import json
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from evaluation.advanced_eval import (
    CRITERIA, FindingJudgment, JudgeClient, _load_saved, _saved_rows, evaluate_saved,
    judge_messages, load_faithfulness, main, rag_contexts, ragas_sample, select_examples,
)
from evaluation.benchmark_pipeline import APPROACHES
from evaluation.benchmark_services import RequestBudget, Telemetry
from evaluation.dataset import DATASET, GUIDELINES, load_dataset
from evaluation.metrics import PredictedFinding
from reports.report import AuditFinding


def scores(value=2):
    return {key: {"score": value, "justification": "The source supports this assessment."} for key in CRITERIA}


@pytest.mark.parametrize("bad", [-1, 3, True, "2"])
def test_score_validation(bad):
    with pytest.raises(ValidationError):
        FindingJudgment.model_validate(scores(bad))


def test_each_rubric_score_needs_a_nonblank_reason():
    payload = scores()
    payload["uncertainty_handling"]["justification"] = " "
    with pytest.raises(ValidationError):
        FindingJudgment.model_validate(payload)


def test_selection_is_reproducible_and_excludes_unpaired_or_unreviewed():
    scenarios = ("clear_positive", "legitimate_negative", "ambiguous", "multi_label", "adversarial")
    examples = [SimpleNamespace(example_id=f"T{i:03}", split="development", input_type="text",
                                review_status="reviewed", primary_scenario=scenario)
                for i, scenario in enumerate([*scenarios, "clear_positive", "clear_positive", "clear_positive"])]
    success = {"report": {"findings": []}, "final": {"findings": [], "failure": None}}
    traces = {(e.example_id, a): success for e in examples for a in APPROACHES}
    del traces[("T000", "rag")]
    examples[-1].review_status = "pending"
    selected = select_examples(reversed(examples), traces)
    assert [e.example_id for e in selected] == ["T005", "T001", "T002", "T003", "T004", "T006"]


@pytest.fixture
def benchmark_source(tmp_path):
    # Build synthetic checkpoints for the reviewed development scenarios. Real
    # local run artifacts can predate the frozen dataset and are optional.
    example_ids = ["T008", "T043", "T072", "T086", "T096", "T011"]
    manifest = {
        "run_id": "offline-fixture",
        "configuration": {
            "split": "development", "approaches": APPROACHES, "example_ids": example_ids,
            "dataset_sha256": hashlib.sha256(DATASET.read_bytes()).hexdigest(),
            "legal_corpus_sha256": hashlib.sha256(GUIDELINES.read_bytes()).hexdigest(),
        },
    }
    (tmp_path / "run.json").write_text(json.dumps(manifest))
    for example in load_dataset():
        if example.example_id not in example_ids:
            continue
        for approach in APPROACHES:
            references = example.expected_findings if approach != "rag" else example.expected_findings[:1]
            findings, elements = [], []
            for index, reference in enumerate(references, start=1):
                finding = {
                    "finding_id": f"F{index:03}", "pattern_id": reference.pattern_id,
                    "pattern_name": reference.pattern_id, "clause": reference.clause,
                    "evidence_status": reference.evidence_status, "confidence": "medium",
                    "missing_evidence": reference.missing_evidence, "reasoning": "Fixture assessment.",
                    "suggested_fix": "Check the interface.",
                    "evidence": [{"content": reference.evidence, "evidence_type": "textual",
                                  "source_screen": None, "verification_method": "exact_text_match"}],
                }
                findings.append(finding)
                elements.append({
                    "element": {"evidence": reference.evidence}, "accepted": [finding],
                    "legal_context": f"Supplied context for {reference.pattern_id}",
                    "retrieval": {"ranking": [{"pattern_id": reference.pattern_id, "score": 0.2}]},
                })
            key = {"example_id": example.example_id, "approach": approach}
            trace = {
                **key, "report": {"findings": findings}, "findings_before_deduplication": findings,
                "deduplication": {"fallback": True}, "elements": elements,
                "final": {**key, "failure": None, "findings": [
                    PredictedFinding.model_validate(AuditFinding.model_validate(finding)).model_dump()
                    for finding in findings
                ]},
            }
            (tmp_path / f"{example.example_id}-{approach}.json").write_text(json.dumps(trace))
    return tmp_path


@pytest.fixture
def benchmark_rows(benchmark_source):
    _, examples, traces = _load_saved(benchmark_source)
    _, rows = _saved_rows(examples, traces)
    return rows


def test_saved_rag_uses_exact_contributing_context_and_blind_judge(benchmark_rows, benchmark_source):
    example, _, findings, contexts = next(row for row in benchmark_rows if row[1] == "rag" and row[2])
    finding = findings[0]
    trace = json.loads((benchmark_source / f"{example.example_id}-rag.json").read_text())
    sample = ragas_sample(example.text, finding, contexts[finding.finding_id])
    assert sample["user_input"] == example.text
    assert sample["retrieved_contexts"] == [example.text, trace["elements"][0]["legal_context"]]
    assert finding.reasoning in sample["response"]
    assert not any(a in judge_messages(example.text, finding, {})[1].content for a in ("llm_only", "all_definitions"))
    trace["elements"][0]["legal_context"] = None
    assert rag_contexts(trace) == {}


