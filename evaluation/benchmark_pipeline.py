"""Benchmark stages built from the production prompts, schemas and validators."""

import hashlib
import json
from uuid import uuid4

from evaluation.benchmark_services import BudgetExhausted, ExperimentMismatch, Telemetry
from evaluation.dataset import ROOT
from evaluation.metrics import AuditFailure, AuditPrediction, Measurements, PredictedEvidence, PredictedFinding
from exceptions import AuditError
from model_reliability import error_details

APPROACHES = ("llm_only", "all_definitions", "rag")
ORACLE = "oracle_reference_informed"


def _dump(items):
    return [item.model_dump(mode="json") for item in items]


def _error(stage, error):
    details = error_details(error)
    return {"stage": error.stage if isinstance(error, AuditError) else stage,
            "error_type": type(error.__cause__ or error).__name__,
            **{k: v for k, v in details.items() if k != "error_type" and v is not None
               and details["error_category"] != "unknown"}}


def detect(example, services, pricing):
    from detection.detector import DetectionResult, build_detection_prompt
    from detection.image_detector import ImageDetectionResult, build_image_detection_prompt, build_image_message
    from validation.validator import validate_evidence, validate_image_evidence, validate_screen_context

    telemetry = Telemetry(pricing)
    trace = {"detection_id": str(uuid4()), "detected": None, "accepted": None, "rejected": None, "error": None}
    stage = "detection"
    try:
        with telemetry.measure(stage):
            if example.input_type == "text":
                result = services.generate("text_detection", DetectionResult,
                                           build_detection_prompt(example.text), telemetry)
            else:
                stage = "image_validation"
                paths = [ROOT / path for path in example.screenshot_paths]
                if any(path.resolve().parent != (ROOT / "screenshots").resolve()
                       or path.suffix != ".png" for path in paths):
                    raise ValueError("Benchmark screenshot path escapes the fixture directory.")
                message = build_image_message(build_image_detection_prompt(), paths)
                stage = "detection"
                result = services.generate("image_detection", ImageDetectionResult, [message], telemetry)
            trace["detected"] = _dump(result.elements)

        stage = "detection_validation"
        with telemetry.measure(stage):
            if example.input_type == "text":
                valid, rejected = validate_evidence(result, example.text)
            else:
                valid, rejected = validate_image_evidence(result, len(example.screenshot_paths))
                screens, discarded = validate_screen_context(result, len(example.screenshot_paths))
                trace.update(
                    detected_screen_context=_dump(result.screen_context),
                    accepted_screen_context=_dump(screens),
                    rejected_screen_context=[
                        {"screen": screen.model_dump(mode="json"), "reason": reason}
                        for screen, reason in discarded
                    ],
                )
            trace.update(accepted=_dump(valid), rejected=_dump(rejected))
    except (BudgetExhausted, ExperimentMismatch) as error:
        error.trace = {**trace, "telemetry": telemetry.snapshot()}
        raise
    except Exception as error:
        trace["error"] = _error(stage, error)
    trace["telemetry"] = telemetry.snapshot()
    return trace


def element_fingerprint(element):
    """Stable key for a manually assessed observation, not a relevance inference."""
    content = {key: element.get(key) for key in ("element_type", "evidence", "evidence_type", "source_screen")}
    return hashlib.sha256(json.dumps(content, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _ranked_context(approach, documents, element, services, settings, telemetry, trace, aligned_ids):
    if approach == "llm_only" or approach == "all_definitions":
        return documents
    if approach == ORACLE:
        trace["oracle"] = True
        return [doc for doc in documents if doc.metadata["pattern_id"] in aligned_ids]

    query = f"Evidence: {element.evidence}"
    if settings["query_mode"] == "evidence_plus_explanation":
        query += f"\nExplanation: {element.explanation}"
    trace["retrieval"] = {"query": query, "ranking": None, "score_kind": "chroma_distance_lower_is_closer"}
    results = services.retrieve(query, settings["top_k"], telemetry)
    trace["retrieval"]["ranking"] = [
        {"pattern_id": doc.metadata["pattern_id"], "score": score}
        for doc, score in results
    ]
    if not results:
        raise ValueError("The retriever returned no legal documents.")
    return [doc for doc, _ in results]


