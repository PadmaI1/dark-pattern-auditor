"""Trace the bundled synthetic checkout through the production image audit.

Run from the repository root. Live mode can audit the original checkout
twice and each benign control once, with at most 30 SDK attempts total.
The JSON contains parsed observations and safe attempt metadata.
"""

import argparse
import base64
from contextlib import ExitStack, redirect_stdout
from io import StringIO
import json
import logging
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from unittest.mock import patch

from exceptions import AuditError
from model_reliability import error_details, log


ROOT = Path(__file__).resolve().parents[1]
SCREENS = [ROOT / "samples" / f"checkout{index}.png" for index in range(1, 4)]
MAX_ATTEMPTS = 30


def dump(value):
    return [item.model_dump(mode="json") for item in value]


def verify_message(paths=SCREENS):
    from detection.image_detector import build_image_detection_prompt, build_image_message

    blocks = build_image_message(build_image_detection_prompt(), paths).content
    assert len(blocks) == 1 + 2 * len(paths)
    verified = []
    for index, path in enumerate(paths, start=1):
        assert blocks[index * 2 - 1]["text"] == f"Screenshot {index}:"
        data_url = blocks[index * 2]["image_url"]["url"]
        data_type, encoded = data_url.split(",", 1)
        assert data_type == "data:image/png;base64"
        assert base64.b64decode(encoded, validate=True) == path.read_bytes()
        verified.append({"source_screen": index, "sample": path.name, "original_bytes_match": True})
    return verified


def trace_audit(paths=SCREENS):
    import main
    from classification import classifier

    trace = {"classifications": [], "provider_attempts": []}
    stage_call = main.stage_call
    safeguards = classifier.apply_uncertainty_safeguards
    current_stage = "audit"

    class AttemptLog(logging.Handler):
        def emit(self, record):
            event = getattr(record, "audit_event", {})
            if event.get("event") in {"model_attempt", "deduplication_fallback"}:
                trace["provider_attempts"].append(event)

    def capture_raw(result, input_type):
        trace["classifications"][-1]["raw"] = dump(result.matches)
        return safeguards(result, input_type)

    def capture_stage(stage, function, *args, **kwargs):
        nonlocal current_stage
        current_stage = stage
        if stage == "classification":
            trace["classifications"].append({
                "target": args[0].model_dump(mode="json"),
                "journey_context": kwargs["original_text"],
                "legal_pattern_ids": [doc.metadata["pattern_id"] for doc in args[1]],
            })
        result = stage_call(stage, function, *args, **kwargs)
        if stage == "detection":
            trace["raw_detection"] = dump(result.elements)
            trace["raw_screen_context"] = dump(result.screen_context)
        elif stage == "detection_validation":
            accepted, rejected = result
            trace["accepted_observations"] = dump(accepted)
            trace["rejected_observations"] = [
                {"observation": item.model_dump(mode="json"), "reason": (
                    "blank evidence" if not item.evidence.strip() else
                    "blank explanation" if not item.explanation.strip() else
                    "screen number outside supplied range"
                )}
                for item in rejected
            ]
        elif stage == "screen_context_validation":
            accepted, rejected = result
            trace["accepted_screen_context"] = dump(accepted)
            trace["rejected_screen_context"] = [
                {"screen": screen.model_dump(mode="json"), "reason": reason}
                for screen, reason in rejected
            ]
        elif stage == "classification_validation":
            accepted, rejected = result
            trace["classifications"][-1].update(
                accepted=dump(accepted),
                rejected=[{"match": item.model_dump(mode="json"), "reason": "unknown pattern ID"} for item in rejected],
            )
        elif stage == "report":
            trace["before_deduplication"] = dump(result.findings)
        elif stage == "deduplication":
            trace["deduplication_groups"] = result.model_dump(mode="json")
        elif stage == "deduplication_merge":
            trace["after_deduplication"] = dump(result)
        return result

    handler = AttemptLog()
    started = monotonic()
    with ExitStack() as stack:
        previous_level = log.level
        log.setLevel(logging.INFO)
        log.addHandler(handler)
        stack.callback(log.setLevel, previous_level)
        stack.callback(log.removeHandler, handler)
        stack.enter_context(patch.object(main, "stage_call", capture_stage))
        stack.enter_context(patch.object(classifier, "apply_uncertainty_safeguards", capture_raw))
        # The validator also prints rejected IDs. Keep stdout as one JSON document.
        stack.enter_context(redirect_stdout(StringIO()))
        try:
            trace["report"] = main.audit_images(paths).model_dump(mode="json")
        except AuditError as error:
            trace["error"] = {"stage": error.stage, "type": type(error.__cause__ or error).__name__}
        except Exception as error:
            trace["error"] = {"stage": current_stage, "type": type(error).__name__}
    trace["latency_ms"] = round((monotonic() - started) * 1000, 1)
    return trace


