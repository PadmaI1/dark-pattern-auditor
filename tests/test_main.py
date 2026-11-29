from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

from PIL import Image
import pytest

import main
from classification import classifier
from detection import detector, image_detector
from evaluation.dataset import ANNEXURE_IDS
from legal import knowledge_base
from reports.report import AuditReport

from exceptions import AuditError
from reports.deduplication import create_default_groups

from detection.detector import (
    SuspiciousElement,
    DetectionResult
)

@pytest.fixture
def sample_detection():

    return DetectionResult(
        elements=[
            SuspiciousElement(
                element_type="urgency_claim",
                evidence="Only 2 items left!",
                explanation="The statement creates urgency."
            )
        ]
    )

def test_detection_failure(monkeypatch):

    def failing_detector(text):

        raise RuntimeError(
            "Simulated detection failure"
        )

    monkeypatch.setattr(
        main,
        "detect_elements",
        failing_detector
    )

    with pytest.raises(AuditError) as exc_info:

        main.audit_text(
            text="Only 2 items left!"
        )

    assert exc_info.value.stage == "detection"

    assert exc_info.value.message == (
        "Unable to detect suspicious elements."
    )

    assert isinstance(
        exc_info.value.__cause__,
        RuntimeError
    )

def test_legal_context_load_failure(
    monkeypatch,
    sample_detection
):

    def successful_detector(text):

        return sample_detection

    def failing_loader():

        raise RuntimeError(
            "Simulated local corpus failure"
        )

    monkeypatch.setattr(
        main,
        "detect_elements",
        successful_detector
    )

    monkeypatch.setattr(
        main,
        "load_canonical_documents",
        failing_loader
    )

    with pytest.raises(AuditError) as exc_info:

        main.audit_text(
            text="Only 2 items left!"
        )

    assert exc_info.value.stage == "legal_context"

    assert exc_info.value.message == (
        "Unable to load canonical legal definitions."
    )

