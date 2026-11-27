def validate_evidence(detection_result, original_text):

    valid_elements = []
    rejected_elements = []

    for element in detection_result.elements:

        if (
            element.evidence.strip()
            and element.evidence in original_text
        ):
            valid_elements.append(element)

        else:
            rejected_elements.append(element)

    return valid_elements, rejected_elements

def validate_classification(classification_result, retrieved_documents):
    # Build a lookup of legal patterns that Chroma actually retrieved.
    retrieved_patterns = {
        document.metadata["pattern_id"]: document.metadata
        for document in retrieved_documents
    }

    valid_matches = []
    rejected_matches = []

    for match in classification_result.matches:

        # Reject any category that wasn't retrieved.
        if match.pattern_id not in retrieved_patterns:

            print("\nCLASSIFICATION REJECTED")

            print("Generated ID:", repr(match.pattern_id))

            print(
                "Allowed IDs:",
                list(retrieved_patterns.keys())
            )

            rejected_matches.append(match)
            continue

        # Get the authoritative name and clause from our own metadata.
        legal_metadata = retrieved_patterns[match.pattern_id]

        # Rebuild the match using trusted legal metadata.
        corrected_match = match.model_copy(
            update={
                "pattern_name": legal_metadata["pattern_name"],
                "clause": legal_metadata["clause"]
            }
        )

        valid_matches.append(corrected_match)

    return valid_matches, rejected_matches


def validate_image_evidence(
    detection_result,
    total_screens
):

    valid_elements = []
    rejected_elements = []

    for element in detection_result.elements:

        if not element.evidence.strip():

            rejected_elements.append(element)
            continue

        if not element.explanation.strip():

            rejected_elements.append(element)
            continue

        if not 1 <= element.source_screen <= total_screens:

            rejected_elements.append(element)
            continue

        valid_elements.append(element)

    return valid_elements, rejected_elements


def validate_screen_context(detection_result, total_screens):
    """Keep one structurally validated context entry per supplied screen."""
    accepted = {}
    rejected = []
    for screen in detection_result.screen_context:
        if not 1 <= screen.source_screen <= total_screens:
            rejected.append((screen, "screen number outside supplied range"))
        elif screen.source_screen in accepted:
            rejected.append((screen, "duplicate screen number"))
        else:
            accepted[screen.source_screen] = screen
    return [accepted[number] for number in sorted(accepted)], rejected
