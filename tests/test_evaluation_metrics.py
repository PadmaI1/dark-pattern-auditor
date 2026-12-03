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


def test_augmenting_path_rematches_initial_choice():
    example = text_example(refs=[
        reference(BASKET, "alpha red"), reference(BASKET, "beta blue"),
        reference(BASKET, "gamma green"), reference(DRIP, "fee"),
    ], scenario="multi_label")
    # Every basket reference has two candidates, so degree ordering alone cannot solve this.
    a, b, c = (predicted(evidence="alpha red"), predicted(evidence="alpha red"),
               predicted(evidence="beta blue"))
    a.evidence.append(PredictedEvidence(content="beta blue"))
    b.evidence.append(PredictedEvidence(content="gamma green"))
    c.evidence.append(PredictedEvidence(content="gamma green"))
    scores = overall([example], [run(example, a, b, c, predicted(DRIP, "fee"))])
    assert scores["findings"]["tp"] == 4


def test_lexical_overlap_grounding_and_threshold_are_independent():
    example = text_example(refs=[reference()])
    paraphrase = predicted(evidence="MEAL INSURANCE was added")
    loose = overall([example], [run(example, paraphrase)])
    strict = overall([example], [run(example, paraphrase)], thresholds=MatchThresholds(text=.8))
    assert loose["findings"]["tp"] == 1
    assert loose["evidence"]["mean_matched_overlap"]["text"] == pytest.approx(4/6)
    assert loose["evidence"]["text_ungrounded_rate"]["value"] == 1
    assert strict["findings"]["tp"] == 0
    assert strict["evidence"]["mean_best_overlap_per_reference"]["text"] == pytest.approx(4/6)


def test_wrong_screen_in_range_and_out_of_range():
    example = Example(
        example_id="I001", scenario_group="group", input_type="image", source_type="synthetic_mock",
        screenshot_paths=["a.png", "b.png"], screen_transcripts=["first", "second"],
        expected_findings=[reference(screen=2, kind="visual")], primary_scenario="clear_positive",
        label_reasoning="Synthetic.", review_status="reviewed", split="test",
    )
    wrong = predicted(screen=1, kind="visual")
    wrong.evidence.append(PredictedEvidence(content="unrelated", source_screen=9))
    score = overall([example], [run(example, wrong)])
    assert score["categories"]["micro"]["tp"] == 1
    assert score["findings"]["tp"] == 0
    assert score["evidence"]["valid_screenshot_index"]["value"] == .5
    assert score["evidence"]["correct_screen_on_lexically_aligned_findings"]["value"] == 0
    assert score["evidence"]["text_exact_grounding"]["value"] is None
    right = predicted(screen=2, kind="visual", status="requires_verification")
    score = overall([example], [run(example, right)])
    assert score["findings"]["tp"] == 1
    assert score["evidence"]["mean_matched_visual_description_overlap"] == 1
    assert score["evidence"]["matched_image_entries_on_reference_screen"]["value"] == 1


def test_citation_types_and_uncertainty():
    ambiguous = text_example(refs=[reference(pending=True)], scenario="ambiguous")
    positive = text_example("T002", [reference(DRIP, SECOND)])
    predictions = [
        run(ambiguous, predicted(clause=CLAUSES[DRIP], confidence="high")),
        run(positive, predicted(DRIP, SECOND, clause="Item 45", status="requires_verification",
                                confidence="high"), predicted("unknown", clause=CLAUSES[BASKET])),
    ]
    result = evaluate([ambiguous, positive], predictions, prediction_stage="raw")
    assert result["prediction_stage"] == "raw"
    rag = result["approaches"]["rag"]
    scores = rag["overall"]
    assert scores["citations"]["valid_pattern_id"]["value"] == 2/3
    assert scores["citations"]["valid_clause_format"]["value"] == 2/3
    assert scores["citations"]["canonical_clause_match"]["value"] == 0
    assert scores["citations"]["reference_clause_match"]["value"] == 0
    u = scores["uncertainty"]
    assert u["status_accuracy"]["value"] == 0
    assert u["overclaiming_rate"]["value"] == u["underclaiming_rate"]["value"] == 1
    assert u["high_confidence_requiring_verification"]["value"] == 1
    assert u["high_confidence_on_verification_reference"]["value"] == 1
    assert u["status_confusion"]["requires_verification"]["supported"] == 1
    assert u["unmatched_predictions"] == 1
    assert rag["breakdowns"]["primary_scenario"]["ambiguous"]["findings"]["tp"] == 1


def test_missing_metadata_has_distinct_status_and_no_invented_measurements():
    example = text_example(refs=[reference()])
    prediction = predicted()
    prediction.evidence_status = None
    prediction.confidence = None
    scores = overall([example], [run(example, prediction)])
    assert scores["uncertainty"]["status_confusion"]["supported"]["missing"] == 1
    assert scores["uncertainty"]["high_confidence_requiring_verification"]["value"] is None
    assert scores["operations"]["total_tokens"] == {"observed": 0, "sum": None, "mean": None}


def test_failures_missing_runs_and_successful_empty_outcomes():
    failure = text_example(refs=[reference()])
    absent = text_example("T002", [reference()])
    negative = text_example("T003", scenario="legitimate_negative")
    output = evaluate([failure, absent, negative], [
        AuditPrediction(example_id=failure.example_id, approach="rag",
                        failure=AuditFailure(stage="retrieval"), measurements=Measurements(retries=0)),
        run(negative, measurements=Measurements(latency_ms=10, stage_latency_ms={"detection": 4})),
    ])
    rag = output["approaches"]["rag"]
    scores = rag["overall"]
    assert scores["coverage"] == {
        "eligible": 3, "received": 2, "successful": 1, "failed": 1, "missing": 1,
        "failure_stages": {"retrieval": 1}, "scored_fraction": {"numerator": 1, "denominator": 3, "value": 1/3},
    }
    assert scores["findings"]["fn"] == 0
    assert scores["categories"]["exact_set_match_accuracy"] == 1
    assert scores["operations"]["latency_ms"]["mean"] == 10
    assert scores["operations"]["stage_latency_ms.detection"]["sum"] == 4
    assert scores["operations"]["retries"]["sum"] == 0
    assert [v["outcome"] for v in rag["examples"].values()] == ["failed", "missing", "success"]
    json.dumps(output, allow_nan=False)


