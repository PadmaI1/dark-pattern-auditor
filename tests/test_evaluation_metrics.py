import json

import pytest

from evaluation.dataset import Example, Finding, INDEPENDENT_CHECK
from evaluation.metrics import (
    CLAUSES, AuditFailure, AuditPrediction, MatchThresholds, Measurements,
    PredictedEvidence, PredictedFinding, RetrievalQuery, evaluate, evaluate_retrieval,
)
from reports.report import AuditEvidence, AuditFinding

BASKET = "basket_sneaking"
DRIP = "drip_pricing"
URGENCY = "false_urgency"
FIRST = "paid meal insurance was automatically added"
SECOND = "paid cutlery pack was automatically added"


def reference(pattern=BASKET, evidence=FIRST, *, screen=None, pending=False, kind="textual"):
    return Finding(
        pattern_id=pattern, clause=CLAUSES[pattern], evidence=evidence, source_screen=screen,
        evidence_type=kind, label_reasoning="Synthetic observation.",
        evidence_status="requires_verification" if pending or screen else "supported",
        missing_evidence=[INDEPENDENT_CHECK] if screen else ["Confirm consent."] if pending else [],
    )


def text_example(example_id="T001", refs=(), *, scenario="clear_positive", review="reviewed", split="development"):
    return Example(
        example_id=example_id, scenario_group=example_id, input_type="text",
        text=" ".join(f.evidence for f in refs) or "Total ₹250. Delivery included.",
        expected_findings=list(refs), primary_scenario=scenario, source_type="synthetic_text",
        label_reasoning="Fixture case.", review_status=review, split=split,
    )


def predicted(pattern=BASKET, evidence=FIRST, *, screen=None, clause=None, status="supported",
              confidence="medium", kind="textual"):
    return PredictedFinding(
        pattern_id=pattern, clause=CLAUSES.get(pattern) if clause is None else clause,
        evidence=[PredictedEvidence(content=evidence, source_screen=screen, evidence_type=kind)],
        evidence_status=status, confidence=confidence,
    )


def run(example, *predictions, approach="rag", **kwargs):
    return AuditPrediction(example_id=example.example_id, approach=approach,
                           findings=list(predictions), **kwargs)


def overall(examples, runs, **options):
    return evaluate(examples, runs, **options)["approaches"]["rag"]["overall"]


def test_perfect_multilabel_and_legitimate_negative():
    example = text_example(refs=[reference(), reference(DRIP, SECOND)], scenario="multi_label")
    negative = text_example("T002", scenario="legitimate_negative")
    result = overall([example, negative], [run(example, predicted(), predicted(DRIP, SECOND)), run(negative)])
    category = result["categories"]
    assert category["micro"] == dict(tp=2, fp=0, fn=0, support=2, precision=1, recall=1, f1=1)
    assert category["macro"] == pytest.approx(dict(precision=2/13, recall=2/13, f1=2/13))
    assert category["per_category"][URGENCY]["support"] == 0
    assert category["exact_set_match_accuracy"] == category["sample_jaccard"] == 1
    assert category["negative_false_alarm_rate"]["value"] == 0
    assert result["findings"]["f1"] == 1
    assert result["evidence"]["text_exact_grounding"]["value"] == 1


def test_wrong_unknown_and_no_detection():
    example = text_example(refs=[reference(), reference(DRIP, SECOND)], scenario="multi_label")
    negative = text_example("T002", scenario="legitimate_negative")
    missed = text_example("T003", [reference(URGENCY)])
    result = overall([example, negative, missed], [
        run(example, predicted(), predicted("unknown")), run(negative, predicted(URGENCY)), run(missed),
    ])
    c = result["categories"]
    assert c["micro"] == dict(tp=1, fp=2, fn=2, support=3, precision=1/3, recall=1/3, f1=1/3)
    assert c["unknown_pattern_false_positives"] == {"unknown": 1}
    assert c["exact_set_match_accuracy"] == 0
    assert c["sample_jaccard"] == pytest.approx(1/9)
    assert c["negative_false_alarm_rate"]["value"] == 1
    assert c["positive_no_detection_rate"]["value"] == .5


def test_maximum_one_to_one_matching_with_duplicate_pattern_and_multi_evidence():
    example = text_example(refs=[
        reference(), reference(BASKET, SECOND), reference(DRIP, "hidden handling fee"),
    ], scenario="multi_label")
    flexible = predicted()
    flexible.evidence.append(PredictedEvidence(content=SECOND))
    constrained = predicted()
    wrong = predicted(BASKET, "made up evidence")
    for predictions in ([flexible, constrained, wrong], [wrong, constrained, flexible]):
        result = evaluate([example], [run(example, *predictions)])["approaches"]["rag"]
        counts = result["overall"]["findings"]
        analysis = result["examples"]["T001"]["finding_analysis"]
        assert (counts["tp"], counts["fp"], counts["fn"], counts["f1"]) == (2, 1, 1, 2/3)
        assert [predictions[m["prediction_index"]] for m in analysis["matches"]] == [constrained, flexible]
        assert analysis["missed_expected_indices"] == [2]
        assert predictions[analysis["unmatched_prediction_indices"][0]] == wrong
    duplicates = overall([example], [run(example, constrained, constrained)])
    assert duplicates["findings"]["tp"] == 1
    assert duplicates["findings"]["fp"] == 1
    assert duplicates["categories"]["micro"]["fp"] == 0


