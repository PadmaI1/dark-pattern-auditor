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

def test_classification_failure(
    monkeypatch,
    sample_detection
):

    def successful_detector(text):

        return sample_detection

    def failing_classifier(
        element,
        retrieved_documents,
        original_text
    ):

        raise RuntimeError(
            "Simulated classification failure"
        )

    monkeypatch.setattr(
        main,
        "detect_elements",
        successful_detector
    )

    monkeypatch.setattr(
        main,
        "classify_element",
        failing_classifier
    )

    with pytest.raises(AuditError) as exc_info:

        main.audit_text(
            text="Only 2 items left!"
        )

    assert exc_info.value.stage == "classification"

    assert exc_info.value.message == (
        "Unable to classify suspicious element."
    )

def test_audit_with_no_findings(monkeypatch):

    def empty_detector(text):

        return DetectionResult(
            elements=[]
        )

    monkeypatch.setattr(
        main,
        "detect_elements",
        empty_detector
    )

    monkeypatch.setattr(main, "identify_duplicate_findings", create_default_groups)

    report = main.audit_text(
        text="Product price: ₹500"
    )

    assert report.findings == []

    assert report.summary.total_findings == 0

    assert report.summary.unique_patterns == 0

    assert report.summary.rejected_elements == 0

    assert report.summary.rejected_matches == 0

    assert report.input_type == "text"

@pytest.mark.parametrize(
    "invalid_input",
    [
        "",
        "   ",
        "\n\n",
        None,
        123
    ]
)
def test_invalid_input(invalid_input):

    with pytest.raises(AuditError) as exc_info:

        main.audit_text(
            text=invalid_input
        )

    assert exc_info.value.stage == "input_validation"

def test_empty_legal_context(
    monkeypatch,
    sample_detection
):

    def successful_detector(text):

        return sample_detection

    def empty_loader():

        return []

    monkeypatch.setattr(
        main,
        "detect_elements",
        successful_detector
    )

    monkeypatch.setattr(
        main,
        "load_canonical_documents",
        empty_loader
    )

    def unexpected_classifier(*args, **kwargs):

        pytest.fail(
            "Classification should not run when the legal corpus is empty."
        )

    monkeypatch.setattr(
        main,
        "classify_element",
        unexpected_classifier
    )

    with pytest.raises(AuditError) as exc_info:

        main.audit_text(
            text="Only 2 items left!"
        )

    assert exc_info.value.stage == "legal_context"

    assert exc_info.value.message == (
        "No canonical legal definitions were loaded."
    )


def test_production_import_does_not_load_chroma():
    subprocess.run(
        [sys.executable, "-c", """
import importlib.abc
import socket
import sys

class NoChroma(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split(".")[0] in {"chromadb", "langchain_chroma"}:
            raise AssertionError(f"Unexpected import of {fullname}")

sys.meta_path.insert(0, NoChroma())

def no_network(*args, **kwargs):
    raise AssertionError("Unexpected networking during production import")

socket.getaddrinfo = no_network
socket.socket.connect = no_network
socket.socket.connect_ex = no_network
import main
"""],
        cwd=Path(main.__file__).parent,
        check=True,
    )


@pytest.mark.parametrize("modality", ["text", "image"])
def test_production_classifies_with_all_canonical_documents(modality, monkeypatch, tmp_path):
    import langchain_google_genai

    def unexpected(*args, **kwargs):
        pytest.fail("A production audit tried to use embeddings or vector retrieval.")

    monkeypatch.setattr(knowledge_base, "create_vector_store", unexpected)
    monkeypatch.setattr(knowledge_base, "retrieve_relevant_patterns", unexpected)
    monkeypatch.setattr(langchain_google_genai, "GoogleGenerativeAIEmbeddings", unexpected)
    documents = knowledge_base.create_legal_documents(knowledge_base.load_patterns())
    assert tuple(doc.metadata["pattern_id"] for doc in documents) == ANNEXURE_IDS
    legal_context = classifier.format_legal_context(documents)
    loaded = []
    canonical_loader = main.load_canonical_documents

    def load_once():
        loaded.append(True)
        return canonical_loader()

    monkeypatch.setattr(main, "load_canonical_documents", load_once)
    prompts = []

    def classify(prompt):
        prompts.append(prompt)
        assert prompt.endswith(legal_context + "\n")
        if len(prompts) == 2:
            return classifier.ClassificationResult(matches=[])
        return classifier.ClassificationResult(matches=[classifier.PatternMatch(
            pattern_id="saas_billing", pattern_name="Wrong name", clause="Wrong citation",
            reasoning="Trial renewed with a charge.", confidence="high",
            evidence_status="supported", missing_evidence=[],
        )])

    client = "image_structured_llm" if modality == "image" else "structured_llm"
    monkeypatch.setattr(classifier, client, SimpleNamespace(invoke=classify))
    evidence = ["Trial renewed for ₹599.", "Cancel from Settings."]
    elements = [
        {"element_type": "other", "evidence": quote, "explanation": "Observed billing text."}
        for quote in evidence
    ]
    if modality == "image":
        screenshot = tmp_path / "billing.png"
        Image.new("RGB", (8, 8)).save(screenshot)
        result = image_detector.ImageDetectionResult.model_validate({
            "elements": [dict(element, source_screen=1, evidence_type="textual") for element in elements]
        })
        monkeypatch.setattr(image_detector, "structured_llm", SimpleNamespace(invoke=lambda _: result))
        report = main.audit_images([screenshot])
    else:
        result = detector.DetectionResult.model_validate({"elements": elements})
        monkeypatch.setattr(detector, "structured_llm", SimpleNamespace(invoke=lambda _: result))
        report = main.audit_text(" ".join(evidence))

    assert loaded == [True]
    assert len(prompts) == 2
    assert AuditReport.model_validate_json(report.model_dump_json()) == report
    assert report.input_type == modality
    assert report.summary.total_findings == 1
    finding, = report.findings
    assert finding.pattern_name == "SaaS Billing"
    assert finding.clause == "Annexure 1, Item 12"
    assert finding.evidence[0].content == evidence[0]
    if modality == "image":
        assert finding.evidence[0].source_screen == 1
        assert finding.evidence_status == "requires_verification"
        assert finding.confidence == "medium"
        assert finding.missing_evidence == [
            "Independent verification of the extracted screenshot observations."
        ]
    else:
        assert finding.evidence[0].source_screen is None
        assert finding.evidence_status == "supported"
        assert finding.confidence == "high"
