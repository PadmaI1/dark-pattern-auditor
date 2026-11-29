from detection.detector import detect_elements

from legal.knowledge_base import load_canonical_documents

from classification.classifier import classify_element

from validation.validator import (
    validate_evidence,
    validate_classification
)

from reports.report import (
    create_audit_report,
    create_audit_summary
)

from reports.deduplication import (
    identify_duplicate_findings,
    merge_findings,
    reassign_finding_ids
)

from exceptions import AuditError
from model_reliability import observe_audit, stage_call

from detection.image_detector import detect_image_elements

from image_processing.context import build_image_context, cited_screen_observations, index_screen_observations

from validation.validator import validate_image_evidence, validate_screen_context

def process_elements(
    valid_elements,
    rejected_elements_count,
    context,
    input_type="text",
    supporting_by_id=None,
):

    findings = []

    rejected_matches_count = 0

    if valid_elements:
        try:
            legal_documents = stage_call("legal_context", load_canonical_documents)
        except Exception as error:
            raise AuditError(
                stage="legal_context",
                message="Unable to load canonical legal definitions."
            ) from error

        if not legal_documents:
            raise AuditError(
                stage="legal_context",
                message="No canonical legal definitions were loaded."
            )

    for element in valid_elements:

        # Classify the element

        try:

            classification_kwargs = {
                "original_text": context
            }

            if input_type == "image":

                classification_kwargs["input_type"] = "image"

            classification_result = stage_call("classification", classify_element,
                element,
                legal_documents,
                **classification_kwargs
            )

        except Exception as error:

            raise AuditError(
                stage="classification",
                message="Unable to classify suspicious element."
            ) from error

        # Validate legal classifications

        valid_matches, rejected_matches = stage_call("classification_validation", validate_classification,
            classification_result,
            legal_documents
        )

        rejected_matches_count += len(rejected_matches)

        for match in valid_matches:

            finding = {
                "element": element.model_dump(),
                "match": match.model_dump()
            }
            if supporting_by_id:
                finding["supporting_evidence"] = cited_screen_observations(element, match, supporting_by_id)
            findings.append(finding)

    # Generate report

    report = stage_call("report", create_audit_report,
        raw_findings=findings,
        rejected_elements_count=rejected_elements_count,
        rejected_matches_count=rejected_matches_count,
        input_type=input_type
    )

    # Deduplicate findings

    deduplication_result = stage_call("deduplication", identify_duplicate_findings,
        report.findings
    )

    merged_findings = stage_call("deduplication_merge", merge_findings,
        report.findings,
        deduplication_result
    )

    final_findings = reassign_finding_ids(
        merged_findings
    )

    # Recalculate summary

    updated_summary = create_audit_summary(
        findings=final_findings,
        rejected_elements_count=rejected_elements_count,
        rejected_matches_count=rejected_matches_count
    )

    final_report = report.model_copy(
        update={
            "findings": final_findings,
            "summary": updated_summary
        }
    )

    return final_report


@observe_audit
def audit_text(text):

    if not isinstance(text, str):

        raise AuditError(
            stage="input_validation",
            message="Input must be a string."
        )

    if not text.strip():

        raise AuditError(
            stage="input_validation",
            message="Input text cannot be empty."
        )

    try:

        detection_result = stage_call("detection", detect_elements, text)

    except Exception as error:

        raise AuditError(
            stage="detection",
            message="Unable to detect suspicious elements."
        ) from error

    valid_elements, rejected_elements = stage_call("detection_validation", validate_evidence,
        detection_result,
        text
    )

    return process_elements(
        valid_elements=valid_elements,
        rejected_elements_count=len(rejected_elements),
        context=text,
        input_type="text"
    )

@observe_audit
def audit_images(image_paths):

    if not isinstance(image_paths, list):

        raise AuditError(
            stage="input_validation",
            message="Image paths must be provided as a list."
        )

    if not 1 <= len(image_paths) <= 5:

        raise AuditError(
            stage="input_validation",
            message="Provide between 1 and 5 screenshots."
        )

    try:

        detection_result = stage_call("detection", detect_image_elements,
            image_paths
        )

    except AuditError:

        raise

    except Exception as error:

        raise AuditError(
            stage="detection",
            message="Unable to detect suspicious elements in screenshots."
        ) from error

    valid_elements, rejected_elements = stage_call("detection_validation", validate_image_evidence,
        detection_result,
        total_screens=len(image_paths)
    )

    screens, _ = stage_call(
        "screen_context_validation", validate_screen_context, detection_result, len(image_paths)
    )
    supporting_by_id = index_screen_observations(screens)
    image_context = build_image_context(valid_elements, supporting_by_id)

    return process_elements(
        valid_elements=valid_elements,
        rejected_elements_count=len(rejected_elements),
        context=image_context,
        input_type="image",
        supporting_by_id=supporting_by_id,
    )

def cli(argv=None):
    import argparse
    import sys

    parser = argparse.ArgumentParser(description="Screen text or screenshots for dark patterns.")
    subcommands = parser.add_subparsers(dest="modality", required=True)
    text_parser = subcommands.add_parser("text", help="Audit website text.")
    text_parser.add_argument("content", help="Website text to audit.")
    image_parser = subcommands.add_parser("image", help="Audit ordered screenshots.")
    image_parser.add_argument("paths", nargs="+", help="One to five screenshot paths.")
    args = parser.parse_args(argv)

    try:
        if args.modality == "text":
            report = audit_text(args.content)
        else:
            report = audit_images(args.paths)
    except AuditError as error:
        print(f"Audit failed ({error.stage}) - {error.message}", file=sys.stderr)
        return 1

    print(report.model_dump_json(indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(cli())
