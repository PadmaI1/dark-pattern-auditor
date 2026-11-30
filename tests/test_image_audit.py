from types import SimpleNamespace

from PIL import Image

import pytest
import main

from exceptions import AuditError

from detection import image_detector
from image_processing import loader

from detection.image_detector import (
    ImageSuspiciousElement,
    ImageDetectionResult
)

from classification.classifier import (
    PatternMatch,
    ClassificationResult
)

from reports.deduplication import create_default_groups

@pytest.fixture
def sample_image_detection():

    return ImageDetectionResult(
        elements=[
            ImageSuspiciousElement(
                element_type="paid_addon",
                evidence="Insurance",
                explanation="An additional paid service.",
                evidence_type="textual",
                source_screen=2
            )
        ]
    )

@pytest.fixture
def sample_classification():

    return ClassificationResult(
        matches=[
            PatternMatch(
                pattern_id="basket_sneaking",
                pattern_name="Basket Sneaking",
                clause="Annexure 1, Item 2",
                reasoning="An insurance add-on is visible.",
                confidence="medium",
                evidence_status="requires_verification",
                missing_evidence=[
                    "Evidence of user consent.",
                    "Independent verification of the extracted screenshot observations."
                ]
            )
        ]
    )

def test_successful_image_audit(
    monkeypatch,
    sample_image_detection,
    sample_classification
):

    def fake_detector(image_paths):

        return sample_image_detection

    def fake_classifier(
        element,
        retrieved_documents,
        original_text,
        input_type="text"
    ):

        assert input_type == "image"

        assert "Screenshot: 2" in original_text

        assert "Evidence: Insurance" in original_text

        assert element.source_screen == 2

        return sample_classification

    monkeypatch.setattr(
        main,
        "detect_image_elements",
        fake_detector
    )

    monkeypatch.setattr(
        main,
        "classify_element",
        fake_classifier
    )

    monkeypatch.setattr(
        main,
        "identify_duplicate_findings",
        create_default_groups
    )

    report = main.audit_images(
        image_paths=["screen1.png", "screen2.png"]
    )

    assert report.input_type == "image"

    assert report.summary.total_findings == 1

    assert report.summary.supported_findings == 0

    assert report.summary.requires_verification == 1

    assert report.summary.unique_patterns == 1

    assert report.summary.rejected_elements == 0

    assert report.summary.rejected_matches == 0

    finding = report.findings[0]

    assert finding.finding_id == "F001"

    assert finding.pattern_id == "basket_sneaking"

    assert finding.clause == "Annexure 1, Item 2"

    assert finding.evidence_status == "requires_verification"

    evidence = finding.evidence[0]

    assert evidence.content == "Insurance"

    assert evidence.source_screen == 2

    assert evidence.evidence_type == "textual"

    assert evidence.verification_method == "model_extracted"

