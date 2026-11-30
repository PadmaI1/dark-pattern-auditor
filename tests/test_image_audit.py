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

def test_image_audit_with_no_findings(monkeypatch):

    def empty_detector(image_paths):

        return ImageDetectionResult(
            elements=[]
        )

    def unexpected_legal_loader(*args, **kwargs):

        pytest.fail(
            "Legal context should not load when no elements are detected."
        )

    monkeypatch.setattr(
        main,
        "detect_image_elements",
        empty_detector
    )

    monkeypatch.setattr(
        main,
        "load_canonical_documents",
        unexpected_legal_loader
    )

    monkeypatch.setattr(
        main,
        "identify_duplicate_findings",
        create_default_groups
    )

    report = main.audit_images(
        image_paths=["screen1.png"]
    )

    assert report.input_type == "image"

    assert report.findings == []

    assert report.summary.total_findings == 0

    assert report.summary.unique_patterns == 0

    assert report.summary.rejected_elements == 0

    assert report.summary.rejected_matches == 0

def test_image_audit_rejects_invalid_source(
    monkeypatch
):

    def fake_detector(image_paths):

        return ImageDetectionResult(
            elements=[
                ImageSuspiciousElement(
                    element_type="paid_addon",
                    evidence="Insurance",
                    explanation="A paid add-on.",
                    evidence_type="textual",
                    source_screen=8
                )
            ]
        )

    def unexpected_legal_loader(*args, **kwargs):

        pytest.fail(
            "Rejected elements must not reach legal context loading."
        )

    monkeypatch.setattr(
        main,
        "detect_image_elements",
        fake_detector
    )

    monkeypatch.setattr(
        main,
        "load_canonical_documents",
        unexpected_legal_loader
    )

    monkeypatch.setattr(
        main,
        "identify_duplicate_findings",
        create_default_groups
    )

    report = main.audit_images(
        image_paths=["screen1.png", "screen2.png"]
    )

    assert report.findings == []

    assert report.summary.total_findings == 0

    assert report.summary.rejected_elements == 1

def test_image_validation_error_preserved(
    monkeypatch
):

    original_error = AuditError(
        stage="image_validation",
        message="Image file does not exist."
    )

    def failing_detector(image_paths):

        raise original_error

    monkeypatch.setattr(
        main,
        "detect_image_elements",
        failing_detector
    )

    with pytest.raises(AuditError) as exc_info:

        main.audit_images(
            image_paths=["missing.png"]
        )

    assert exc_info.value is original_error

    assert exc_info.value.stage == "image_validation"

    assert exc_info.value.message == (
        "Image file does not exist."
    )

def test_image_detection_failure(monkeypatch):

    original_error = RuntimeError(
        "Simulated Gemini failure."
    )

    def failing_detector(image_paths):

        raise original_error

    monkeypatch.setattr(
        main,
        "detect_image_elements",
        failing_detector
    )

    with pytest.raises(AuditError) as exc_info:

        main.audit_images(
            image_paths=["screen1.png"]
        )

    assert exc_info.value.stage == "detection"

    assert exc_info.value.message == (
        "Unable to detect suspicious elements in screenshots."
    )

    assert exc_info.value.__cause__ is original_error

@pytest.mark.parametrize(
    "image_paths",
    [
        None,
        "screen1.png",
        123,
        [],
        ["screen.png"] * 6
    ]
)
def test_invalid_image_audit_input(
    monkeypatch,
    image_paths
):

    def unexpected_detector(*args, **kwargs):

        pytest.fail(
            "Detection should not run for invalid input."
        )

    monkeypatch.setattr(
        main,
        "detect_image_elements",
        unexpected_detector
    )

    with pytest.raises(AuditError) as exc_info:

        main.audit_images(
            image_paths=image_paths
        )

    assert exc_info.value.stage == "input_validation"

@pytest.mark.parametrize("overflow", [0, 1])
def test_combined_size_boundary_at_model_call(tmp_path, monkeypatch, overflow):
    path = tmp_path / "screenshot.png"
    Image.new("RGB", (8, 6)).save(path)
    monkeypatch.setattr(loader, "MAX_AUDIT_IMAGE_BYTES", path.stat().st_size * 2 - overflow)
    monkeypatch.setattr(main, "identify_duplicate_findings", create_default_groups)
    calls = []

    def fake_invoke(messages):
        calls.append(messages)
        return ImageDetectionResult(elements=[])

    monkeypatch.setattr(image_detector, "structured_llm", SimpleNamespace(invoke=fake_invoke))

    if overflow:
        with pytest.raises(AuditError, match="combined limit") as exc_info:
            main.audit_images([path, path])
        assert exc_info.value.stage == "image_validation"
        assert calls == []
    else:
        report = main.audit_images([path, path])
        assert report.input_type == "image"
        assert len(calls) == 1


def test_invalid_later_screenshot_prevents_model_call(tmp_path, monkeypatch):
    valid = tmp_path / "valid.png"
    Image.new("RGB", (8, 6)).save(valid)
    invalid = tmp_path / "invalid.png"
    invalid.write_bytes(b"invalid")

    def unexpected_invoke(*args, **kwargs):
        pytest.fail("Gemini was called before all screenshots passed validation.")

    monkeypatch.setattr(image_detector, "structured_llm", SimpleNamespace(invoke=unexpected_invoke))

    with pytest.raises(AuditError, match="Invalid or corrupted") as exc_info:
        main.audit_images([valid, invalid])
    assert exc_info.value.stage == "image_validation"
