from collections import defaultdict


def index_screen_observations(screens):
    """Assign local reference IDs to validated observations."""
    return {
        f"S{screen.source_screen}.{index}": {
            **observation.model_dump(),
            "source_screen": screen.source_screen,
        }
        for screen in screens
        for index, observation in enumerate(screen.observations, start=1)
    }


def build_image_context(elements, supporting_by_id=None):
    supporting = defaultdict(list)
    for reference, observation in (supporting_by_id or {}).items():
        supporting[observation["source_screen"]].append(
            f'{reference} ({observation["evidence_type"]}): {observation["evidence"]}'
        )

    candidates = defaultdict(list)
    for element in elements:
        candidates[element.source_screen].append(
            f"- {element.element_type} ({element.evidence_type})\n"
            f"Evidence: {element.evidence}\n"
            f"Explanation: {element.explanation}"
        )

    blocks = []
    for screen in sorted(supporting.keys() | candidates.keys()):
        lines = [f"Screenshot: {screen}"]
        if screen in supporting:
            lines.extend(["Supporting observations:", *supporting[screen]])
        if screen in candidates:
            lines.extend(["Suspicious observations:", *candidates[screen]])
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def cited_screen_observations(element, match, supporting_by_id):
    """Resolve model references to existing observations, preserving attribution."""
    seen = {(element.source_screen, element.evidence_type, element.evidence)}
    observations = []
    for reference in getattr(match, "supporting_observation_ids", ()):
        observation = supporting_by_id.get(reference)
        if observation is None:
            continue
        key = (observation["source_screen"], observation["evidence_type"], observation["evidence"])
        if key not in seen:
            seen.add(key)
            observations.append(observation)
    return observations
