from types import SimpleNamespace

import pytest
from pydantic import ValidationError

import main
from classification import classifier
from detection import image_detector
from experiments import trace_checkout
from google.genai._api_client import BaseApiClient
from reports.deduplication import create_default_groups
from reports.report import AuditReport


@pytest.mark.parametrize("screen, observations", [
    ("1", [{"evidence_type": "textual", "evidence": "INR 20"}]),
    (0, [{"evidence_type": "textual", "evidence": "INR 20"}]),
    (1, [{"evidence_type": "textual", "evidence": "  "}]),
    (1, [{"evidence_type": "textual", "evidence": "x" * 241}]),
    (1, [{"evidence_type": "inferred", "evidence": "INR 20"}]),
    (1, []),
    (1, [{"evidence_type": "textual", "evidence": "INR 20"}] * 9),
])
def test_malformed_screen_context_fails_schema_validation(screen, observations):
    with pytest.raises(ValidationError):
        image_detector.ImageDetectionResult.model_validate({
            "elements": [],
            "screen_context": [{"source_screen": screen, "observations": observations}],
        })


@pytest.mark.parametrize("has_target", [True, False])
def test_screen_facts_flow_through_audit_without_extra_classification(monkeypatch, has_target):
    def screen(number, *observations):
        return {
            "source_screen": number,
            "observations": [
                {"evidence_type": kind, "evidence": value} for kind, value in observations
            ],
        }

    detector_result = image_detector.ImageDetectionResult.model_validate({
        "elements": [{
            "element_type": "pricing_information", "evidence": "Handling: ₹149",
            "explanation": "Shown in the payment breakdown.", "source_screen": 3,
            "evidence_type": "textual",
        }] if has_target else [],
        "screen_context": [
            screen(3, ("textual", "Handling: ₹149"), ("textual", "Total ₹2,348")),
            screen(1, ("textual", "Headphones ₹2,000")),
            screen(2, ("visual", "Insurance checkbox visibly checked beside + ₹199")),
            screen(2, ("textual", "Duplicate entry")),
            screen(4, ("textual", "Invalid screen")),
        ],
    })
    detection_calls = []
    classification_calls = []

    def detect(messages):
        detection_calls.append(messages)
        return detector_result

    def classify(prompt):
        classification_calls.append(prompt)
        assert "Compare the same product or service across" in prompt
        assert prompt.count("Pattern ID: ") == 13
        assert prompt.index("Screenshot: 1") < prompt.index("Screenshot: 2") < prompt.index("Screenshot: 3")
        assert "S1.1 (textual): Headphones ₹2,000" in prompt
        assert "S2.1 (visual): Insurance checkbox visibly checked beside + ₹199" in prompt
        assert "S3.2 (textual): Total ₹2,348" in prompt
        assert "Duplicate entry" not in prompt and "Invalid screen" not in prompt
        assert "Source screen: 3" in prompt
        return classifier.ImageClassificationResult(matches=[classifier.ImagePatternMatch(
            pattern_id="drip_pricing", pattern_name="Unexpected name", clause="Unexpected clause",
            reasoning="The handling fee appears in the payment breakdown.", confidence="high",
            evidence_status="supported", missing_evidence=["Earlier disclosure and fee terms."],
            supporting_observation_ids=["S1.1", "S3.2", "S3.1", "S1.1", "S4.1", "invented"],
        )])

    monkeypatch.setattr(image_detector, "structured_llm", SimpleNamespace(invoke=detect))
    monkeypatch.setattr(classifier, "image_structured_llm", SimpleNamespace(invoke=classify))
    monkeypatch.setattr(main, "identify_duplicate_findings", create_default_groups)
    trace = trace_checkout.trace_audit()
    assert "error" not in trace
    assert len(detection_calls) == 1
    assert len(classification_calls) == int(has_target)
    assert [screen["source_screen"] for screen in trace["accepted_screen_context"]] == [1, 2, 3]
    assert [row["reason"] for row in trace["rejected_screen_context"]] == [
        "duplicate screen number", "screen number outside supplied range",
    ]
    report = AuditReport.model_validate(trace["report"])
    assert len(report.findings) == int(has_target)
    if has_target:
        assert trace["classifications"][0]["raw"][0]["evidence_status"] == "supported"
        assert "S3.2 (textual): Total ₹2,348" in trace["classifications"][0]["journey_context"]
        finding = report.findings[0]
        assert finding.clause == "Annexure 1, Item 8"
        assert finding.evidence_status == "requires_verification"
        assert finding.confidence == "medium"
        assert finding.missing_evidence == [
            "Earlier disclosure and fee terms.",
            "Independent verification of the extracted screenshot observations.",
        ]
        assert [(item.content, item.source_screen) for item in finding.evidence] == [
            ("Handling: ₹149", 3), ("Headphones ₹2,000", 1), ("Total ₹2,348", 3),
        ]
        assert all(item.verification_method == "model_extracted" for item in finding.evidence)


@pytest.mark.parametrize("quota", [False, True])
def test_live_budget_counts_sdk_dispatch_and_stops_on_quota(monkeypatch, quota):
    class DailyQuota(Exception):
        code = 429
        details = {"error": {"details": [{"reason": "DAILY_LIMIT_EXCEEDED"}]}}

    attempts = []

    def dispatch(*args):
        attempts.append(None)
        if quota:
            raise DailyQuota()

    def audit(paths):
        for _ in range(11):
            try:
                BaseApiClient._request_once(None, None)
            except (RuntimeError, DailyQuota):
                break
        return {}

    monkeypatch.setattr(BaseApiClient, "_request_once", dispatch)
    monkeypatch.setattr(trace_checkout, "trace_audit", audit)
    result = trace_checkout.run_live([(str(index), []) for index in range(4)])
    assert result["attempts"] == len(attempts) == (1 if quota else 30)
    assert len(result["audits"]) == (1 if quota else 3)
    assert result["stop"] == ("long_window_quota" if quota else "attempt_budget")
