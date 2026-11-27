import pytest

import classification.classifier as classifier

from classification.classifier import (
    PatternMatch,
    ClassificationResult
)

from detection.detector import SuspiciousElement

from detection.image_detector import ImageSuspiciousElement

from langchain_core.documents import Document

@pytest.fixture
def legal_documents():

    return [
        Document(
            page_content=(
                "Basket sneaking involves adding "
                "paid products or services without "
                "the user's consent."
            ),
            metadata={
                "pattern_id": "basket_sneaking",
                "pattern_name": "Basket Sneaking",
                "clause": "Annexure 1, Item 2"
            }
        )
    ]


@pytest.fixture
def image_element():

    return ImageSuspiciousElement(
        element_type="paid_addon",
        evidence="Insurance",
        explanation="An additional paid service.",
        evidence_type="textual",
        source_screen=2
    )

@pytest.mark.parametrize(
    "original_confidence, expected_confidence",
    [
        ("high", "medium"),
        ("medium", "medium"),
        ("low", "low")
    ]
)
def test_image_verification_safeguard(
    monkeypatch,
    legal_documents,
    image_element,
    original_confidence,
    expected_confidence
):

    original_match = PatternMatch(
        pattern_id="basket_sneaking",
        pattern_name="Basket Sneaking",
        clause="Annexure 1, Item 2",
        reasoning="A paid service appears in the cart.",
        confidence=original_confidence,
        evidence_status="supported",
        missing_evidence=[]
    )

    class FakeLLM:

        def invoke(self, prompt):

            return ClassificationResult(
                matches=[original_match]
            )

    monkeypatch.setattr(
        classifier,
        "image_structured_llm",
        FakeLLM()
    )

    result = classifier.classify_element(
        element=image_element,
        retrieved_documents=legal_documents,
        original_text="Screenshot 2: Insurance",
        input_type="image"
    )

    match = result.matches[0]

    assert match.confidence == expected_confidence

    assert match.evidence_status == "requires_verification"

    assert (
        "Independent verification of the extracted screenshot observations."
        in match.missing_evidence
    )

    assert original_match.confidence == original_confidence

    assert original_match.evidence_status == "supported"

