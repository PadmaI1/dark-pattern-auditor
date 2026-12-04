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


def audit(example, approach, services, documents, settings, *, shared_detection=None, alignment=None):
    from classification.classifier import (
        ClassificationResult, ImageClassificationResult, apply_uncertainty_safeguards,
        build_classification_prompt, format_legal_context,
    )
    from detection.detector import SuspiciousElement
    from detection.image_detector import ImageSuspiciousElement, ScreenContext
    from image_processing.context import build_image_context, cited_screen_observations, index_screen_observations
    from reports.deduplication import (
        DeduplicationResult, build_deduplication_prompt, create_default_groups,
        merge_findings, reassign_finding_ids, validate_groups,
    )
    from reports.report import create_audit_evidence, create_audit_report, create_audit_summary
    from validation.validator import validate_classification

    pricing = settings["pricing"]
    telemetry = Telemetry(pricing)
    trace = {
        "example_id": example.example_id, "approach": approach, "audit_id": str(uuid4()),
        "detection": shared_detection,
        "shared_detection": shared_detection is not None and settings.get("detection_mode", "shared") == "shared",
        "elements": [],
        "findings_before_deduplication": None, "findings_after_deduplication": None,
        "deduplication": None, "report": None, "error": None, "diagnostic_skipped": None,
    }
    if approach == ORACLE and (alignment is None or not alignment):
        trace["diagnostic_skipped"] = "no_checked_alignment_for_example"
        trace.update(raw=None, final=None, telemetry=telemetry.snapshot())
        return trace

    raw_findings, accepted_findings = [], []
    raw_complete = False
    budget_error = None
    stage = "detection"
    try:
        if shared_detection is None:
            try:
                trace["detection"] = detect(example, services, pricing)
            except (BudgetExhausted, ExperimentMismatch) as error:
                trace["detection"] = error.trace
                raise
        detection_trace = trace["detection"]
        if detection_trace["error"]:
            trace["error"] = detection_trace["error"]
        else:
            stage = "detection_validation"
            element_schema = SuspiciousElement if example.input_type == "text" else ImageSuspiciousElement
            elements = [element_schema.model_validate(item) for item in detection_trace["accepted"]]
            supporting_by_id = {}
            classification_schema = ClassificationResult
            context = example.text
            if example.input_type == "image":
                classification_schema = ImageClassificationResult
                screens = [
                    ScreenContext.model_validate(item)
                    for item in detection_trace.get("accepted_screen_context", [])
                ]
                supporting_by_id = index_screen_observations(screens)
                context = build_image_context(elements, supporting_by_id)
            rejected_elements = len(detection_trace["rejected"])
            rejected_matches = 0

            if approach == ORACLE:
                fingerprints = [element_fingerprint(row) for row in detection_trace["accepted"]]
                if len(set(fingerprints)) != len(fingerprints) or set(fingerprints) - alignment.keys():
                    trace["diagnostic_skipped"] = "unaligned_detected_element"

            if not trace["diagnostic_skipped"]:
                for index, element in enumerate(elements, start=1):
                    row = {"element_id": f"e{index}", "element": element.model_dump(mode="json")}
                    row["fingerprint"] = element_fingerprint(row["element"])
                    trace["elements"].append(row)
                    stage = "retrieval" if approach == "rag" else "legal_context"
                    aligned = alignment.get(row["fingerprint"]) if approach == ORACLE else None
                    with telemetry.measure(stage):
                        context_documents = _ranked_context(
                            approach, documents, element, services, settings, telemetry, row, aligned,
                        )
                        names_only = approach == "llm_only"
                        legal_context = ("\n".join(f"{doc.metadata['pattern_id']}: {doc.metadata['pattern_name']}"
                                                   for doc in context_documents)
                                         if names_only else format_legal_context(context_documents))
                        row["legal_context"] = legal_context
                    if approach == ORACLE and not context_documents:
                        row.update(raw_classification={"matches": []}, accepted=[], rejected=[])
                        continue

                    stage = "classification"
                    with telemetry.measure(stage):
                        prompt = build_classification_prompt(
                            element, legal_context, context, example.input_type, names_only=names_only,
                        )
                        result = services.generate(stage, classification_schema, prompt, telemetry)
                        row["raw_classification"] = result.model_dump(mode="json")
                        raw_findings.extend({"element": row["element"], "match": match.model_dump()}
                                            for match in result.matches)
                    stage = "classification_validation"
                    with telemetry.measure(stage):
                        safeguarded = apply_uncertainty_safeguards(result, example.input_type)
                        valid, rejected = validate_classification(safeguarded, context_documents)
                        row["accepted"] = _dump(valid)
                        row["rejected"] = [
                            {"match": match.model_dump(mode="json"), "reason": "pattern_id_outside_supplied_context"}
                            for match in rejected
                        ]
                        rejected_matches += len(rejected)
                        for match in valid:
                            finding = {"element": row["element"], "match": match.model_dump()}
                            if supporting_by_id:
                                finding["supporting_evidence"] = cited_screen_observations(
                                    element, match, supporting_by_id,
                                )
                            accepted_findings.append(finding)

                raw_complete = True
                stage = "report"
                with telemetry.measure(stage):
                    report = create_audit_report(accepted_findings, rejected_elements, rejected_matches, example.input_type)
                    trace["findings_before_deduplication"] = _dump(report.findings)
                stage = "deduplication"
                with telemetry.measure(stage):
                    # Preserve the current production policy, including the call for small finding lists.
                    try:
                        groups = services.generate(
                            stage, DeduplicationResult, build_deduplication_prompt(report.findings), telemetry,
                        )
                    except (BudgetExhausted, ExperimentMismatch):
                        raise
                    except Exception as error:
                        trace["deduplication"] = {"fallback": "model_error", "error": _error(stage, error)}
                        groups = create_default_groups(report.findings)
                    else:
                        stage = "deduplication_validation"
                        valid_groups = validate_groups(report.findings, groups)
                        trace["deduplication"] = {"raw_groups": groups.model_dump(mode="json"),
                                                  "fallback": None if valid_groups else "invalid_groups"}
                        if not valid_groups:
                            groups = create_default_groups(report.findings)
                    stage = "deduplication"
                    final_findings = reassign_finding_ids(merge_findings(report.findings, groups))
                    report = report.model_copy(update={
                        "findings": final_findings,
                        "summary": create_audit_summary(final_findings, rejected_elements, rejected_matches),
                    })
                    trace.update(findings_after_deduplication=_dump(final_findings),
                                 report=report.model_dump(mode="json"))
    except (BudgetExhausted, ExperimentMismatch) as error:
        budget_error = error
    except Exception as error:
        trace["error"] = _error(stage, error)
        if trace["elements"]:
            trace["elements"][-1]["error"] = trace["error"]

    independent = shared_detection is None
    trace["warnings"] = [warning for attempt in telemetry.attempts for warning in attempt.get("warnings", [])]
    if trace["detection"]:
        trace["warnings"].extend(warning for attempt in trace["detection"]["telemetry"]["attempts"]
                                 for warning in attempt.get("warnings", []))
    if trace["deduplication"] and trace["deduplication"]["fallback"]:
        trace["warnings"].append({"code": "deduplication_fallback", "reason": trace["deduplication"]["fallback"]})
    trace["telemetry"] = telemetry.snapshot(end_to_end=independent and budget_error is None)
    if independent and trace["detection"] is not None:
        detection_telemetry = trace["detection"]["telemetry"]
        telemetry.stages.update(detection_telemetry["measurements"]["stage_latency_ms"])
        telemetry.attempts[:0] = detection_telemetry["attempts"]
        trace["telemetry"] = telemetry.snapshot(end_to_end=budget_error is None)
    if budget_error is not None:
        budget_error.trace = trace
        raise budget_error
    if trace["diagnostic_skipped"]:
        trace.update(raw=None, final=None)
        return trace

    measurements = Measurements.model_validate(trace["telemetry"]["measurements"])
    failure = AuditFailure(**{k: trace["error"][k] for k in ("stage", "error_type")}) if trace["error"] else None
    raw = [
        PredictedFinding(
            pattern_id=row["match"]["pattern_id"], clause=row["match"]["clause"],
            evidence_status=row["match"]["evidence_status"], confidence=row["match"]["confidence"],
            evidence=[PredictedEvidence.model_validate(create_audit_evidence(row["element"]))],
        )
        for row in raw_findings
    ] if raw_complete else None
    final = [PredictedFinding.model_validate(f) for f in report.findings] if trace["report"] else None
    for key, findings in (("raw", raw), ("final", final)):
        trace[key] = AuditPrediction(
            example_id=example.example_id, approach=approach, measurements=measurements if key == "final" else Measurements(),
            findings=findings, failure=failure if findings is None else None,
        ).model_dump(mode="json")
    return trace
