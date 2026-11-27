import pytest

from detection.detector import (
    SuspiciousElement,
    DetectionResult
)

from validation.validator import validate_evidence


from detection.image_detector import (
    ImageSuspiciousElement,
    ImageDetectionResult
)

from validation.validator import validate_image_evidence


@pytest.mark.parametrize(
    "evidence, expected_valid",
    [
        ("Only 2 items left!", True),
        ("Only 5 items left!", False),
        ("", False),
        (" ", False)
    ]
)
def test_validate_evidence(
    evidence,
    expected_valid
):

    original_text = "Only 2 items left!"

    element = SuspiciousElement(
        element_type="urgency_claim",
        evidence=evidence,
        explanation="Test explanation."
    )

    detection_result = DetectionResult(
        elements=[element]
    )

    valid, rejected = validate_evidence(
        detection_result,
        original_text
    )

    if expected_valid:

        assert valid == [element]
        assert rejected == []

    else:

        assert valid == []
        assert rejected == [element]



@pytest.mark.parametrize(
    "evidence, explanation, source_screen, total_screens, expected_valid",
    [
        ("Insurance", "A paid add-on.", 1, 3, True),

        ("Insurance", "A paid add-on.", 3, 3, True),

        ("Insurance", "A paid add-on.", 4, 3, False),

        ("", "A paid add-on.", 1, 3, False),

        ("   ", "A paid add-on.", 1, 3, False),

        ("Insurance", "", 1, 3, False),

        ("Insurance", "   ", 1, 3, False)
    ]
)

def test_validate_image_evidence(
    evidence,
    explanation,
    source_screen,
    total_screens,
    expected_valid
):

    element = ImageSuspiciousElement(
        element_type="paid_addon",
        evidence=evidence,
        explanation=explanation,
        evidence_type="textual",
        source_screen=source_screen
    )

    detection_result = ImageDetectionResult(
        elements=[element]
    )

    valid_elements, rejected_elements = validate_image_evidence(
        detection_result,
        total_screens
    )

    if expected_valid:

        assert valid_elements == [element]
        assert rejected_elements == []

    else:

        assert valid_elements == []
        assert rejected_elements == [element]

def test_validate_empty_image_detection():

    detection_result = ImageDetectionResult(
        elements=[]
    )

    valid_elements, rejected_elements = validate_image_evidence(
        detection_result,
        total_screens=3
    )

    assert valid_elements == []

    assert rejected_elements == []