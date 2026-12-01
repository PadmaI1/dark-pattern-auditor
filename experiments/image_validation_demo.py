from detection.image_detector import (
    ImageSuspiciousElement,
    ImageDetectionResult
)

from validation.validator import validate_image_evidence


result = ImageDetectionResult(
    elements=[
        ImageSuspiciousElement(
            element_type="urgency_claim",
            evidence="Only 2 left!",
            explanation="Displays limited availability.",
            evidence_type="textual",
            source_screen=1
        ),

        ImageSuspiciousElement(
            element_type="paid_addon",
            evidence="Insurance",
            explanation="An additional paid service.",
            evidence_type="textual",
            source_screen=2
        ),

        ImageSuspiciousElement(
            element_type="pricing_information",
            evidence="Handling: ₹149",
            explanation="An additional fee.",
            evidence_type="textual",
            source_screen=8
        ),

        ImageSuspiciousElement(
            element_type="other",
            evidence="   ",
            explanation="Test explanation.",
            evidence_type="visual",
            source_screen=3
        )
    ]
)


valid_elements, rejected_elements = validate_image_evidence(
    detection_result=result,
    total_screens=3
)


print("VALID ELEMENTS:")

for element in valid_elements:
    print(element.evidence, element.source_screen)


print("\nREJECTED ELEMENTS:")

for element in rejected_elements:
    print(repr(element.evidence), element.source_screen)