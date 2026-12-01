from detection.image_detector import ImageSuspiciousElement

from image_processing.context import build_image_context


elements = [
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
        explanation="An additional paid service costing ₹199.",
        evidence_type="textual",
        source_screen=2
    )
]


context = build_image_context(elements)

print(context)