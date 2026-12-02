import os
from io import BytesIO
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import Mock

from PIL import Image
import pytest
from streamlit.testing.v1 import AppTest

import app
from exceptions import AuditError
from model_reliability import ProviderCallError
from reports.report import AuditReport


APP = Path(app.__file__)
UNTRUSTED = '<script>alert("test")</script> ![pixel](https://example.invalid/pixel)'


@pytest.fixture
def fake_audits(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "offline-test")
    backend = SimpleNamespace(audit_text=Mock(), audit_images=Mock())
    monkeypatch.setitem(sys.modules, "main", backend)
    return backend


def make_report(*, modality="text", empty=False):
    is_image = modality == "image"
    status = "requires_verification" if is_image else "supported"
    return AuditReport.model_validate({
        "report_id": "audit-test",
        "created_at": "2026-12-10T00:00:00+00:00",
        "input_type": modality,
        "summary": {
            "total_findings": int(not empty), "supported_findings": int(not empty and not is_image),
            "requires_verification": int(not empty and is_image), "unique_patterns": int(not empty),
            "rejected_elements": 2, "rejected_matches": 1,
        },
        "findings": [] if empty else [{
            "finding_id": "F001", "pattern_id": "false_urgency", "pattern_name": "False Urgency",
            "clause": "Annexure 1, Item 1", "confidence": "medium", "evidence_status": status,
            "reasoning": UNTRUSTED, "missing_evidence": ["Verify the timer."] if is_image else [],
            "suggested_fix": "Show the actual expiry time.",
            "evidence": [{
                "content": UNTRUSTED, "evidence_type": "textual",
                "source_screen": 2 if is_image else None,
                "verification_method": "model_extracted" if is_image else "exact_text_match",
            }],
        }],
    })


def image_bytes(color):
    image = Image.new("RGB", (12, 12), color)
    with BytesIO() as buffer:
        image.save(buffer, format="PNG")
        return buffer.getvalue()


def test_startup_does_not_import_backend(monkeypatch):
    monkeypatch.setitem(sys.modules, "main", None)
    at = AppTest.from_file(APP).run()
    assert not at.exception
    assert at.title[0].value == "Dark Pattern Auditor"
    assert not at.error
    assert not at.metric


@pytest.mark.parametrize("source", ["", " \t\n"])
def test_empty_text_rejected(fake_audits, source):
    at = AppTest.from_file(APP).run()
    at.text_area[0].set_value(source)
    at.button(key="analyze_text").click().run()
    assert at.error[0].value == "Enter interface text before analyzing."
    fake_audits.audit_text.assert_not_called()


def test_sample_runs_only_on_explicit_analysis_and_state_is_session_local(fake_audits, monkeypatch):
    report = make_report()
    fake_audits.audit_text.return_value = report
    download = Mock(wraps=app.st.download_button)
    monkeypatch.setattr(app.st, "download_button", download)

    at = AppTest.from_file(APP).run()
    at.button(key="load_sample").click().run()
    assert at.text_area[0].value == app.SAMPLE_TEXT
    fake_audits.audit_text.assert_not_called()

    at.button(key="analyze_text").click().run()
    assert not at.exception
    fake_audits.audit_text.assert_called_once_with(app.SAMPLE_TEXT)
    assert [metric.value for metric in at.metric] == ["1", "1", "1", "0"]
    assert any("Annexure 1, Item 1" in item.value for item in at.text)
    assert any("Rejected observations: 2" == item.value for item in at.text)
    assert sum(item.value == UNTRUSTED for item in at.text) == 2
    assert not any(UNTRUSTED in item.value for item in at.markdown)
    assert AuditReport.model_validate_json(download.call_args.kwargs["data"]) == report
    assert download.call_args.kwargs["on_click"] == "ignore"
    assert download.call_args.kwargs["mime"] == "application/json"

    at.run()
    assert not at.warning
    at.text_area[0].set_value("A different input.").run()
    assert "earlier input" in at.warning[0].value
    assert at.metric[0].value == "1"
    second_session = AppTest.from_file(APP).run()
    assert not second_session.metric
    fake_audits.audit_text.assert_called_once()


