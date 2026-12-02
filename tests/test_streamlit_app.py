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


def test_missing_credentials_are_friendly(fake_audits, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    at = AppTest.from_file(APP).run()
    at.text_area[0].set_value("Checkout total ₹200")
    at.button(key="analyze_text").click().run()
    assert at.error[0].value == app.NO_CREDENTIALS
    assert not at.metric
    fake_audits.audit_text.assert_not_called()


def test_empty_report_has_qualified_copy(fake_audits):
    fake_audits.audit_text.return_value = make_report(empty=True)
    at = AppTest.from_file(APP).run()
    at.text_area[0].set_value("Checkout total ₹200")
    at.button(key="analyze_text").click().run()
    assert "No potential dark patterns were identified" in at.info[0].value
    assert "does not establish compliance" in at.info[0].value
    assert at.metric[0].value == "0"


@pytest.mark.parametrize("category", ["long_window_quota", "provider_transient"])
def test_provider_failure_keeps_previous_report_and_hides_exception(fake_audits, category):
    def fail():
        try:
            raise ProviderCallError({"error_category": category}) from RuntimeError("private details")
        except ProviderCallError as error:
            raise AuditError("detection", "private error message") from error

    fake_audits.audit_text.return_value = make_report()
    at = AppTest.from_file(APP).run()
    at.text_area[0].set_value("First checkout")
    at.button(key="analyze_text").click().run()
    fake_audits.audit_text.side_effect = lambda _: fail()
    at.button(key="analyze_text").click().run()
    assert at.error[0].value == app.PROVIDER_MESSAGES[category]
    assert "latest attempt failed" in at.warning[0].value
    assert not at.exception
    assert at.metric[0].value == "1"
    assert fake_audits.audit_text.call_count == 2
    at.run()
    assert fake_audits.audit_text.call_count == 2


@pytest.mark.parametrize("provider_fails", [False, True])
def test_screenshot_order_original_bytes_and_temp_cleanup(fake_audits, provider_fails):
    inputs = [image_bytes("red"), image_bytes("green")]
    staged_paths = []

    def audit(paths):
        staged_paths.extend(paths)
        assert [path.name for path in paths] == ["screen-1.upload", "screen-2.upload"]
        assert [path.read_bytes() for path in paths] == inputs
        if os.name == "posix":
            assert paths[0].parent.stat().st_mode & 0o077 == 0
        if provider_fails:
            raise AuditError("detection", "private error")
        return make_report(modality="image")

    fake_audits.audit_images.side_effect = audit
    at = AppTest.from_file(APP).run()
    at.radio[0].set_value("Screenshots").run()
    at.file_uploader[0].set_value([
        ("../../second.png", inputs[0], "image/png"), ("first.png", inputs[1], "image/png"),
    ]).run()
    assert not at.error
    images = at.get("image")
    assert [image.captions[0] for image in images] == ["Screenshot 1", "Screenshot 2"]
    fake_audits.audit_images.assert_not_called()

    at.button(key="analyze_images").click().run()
    assert not at.exception
    fake_audits.audit_images.assert_called_once()
    assert staged_paths and not staged_paths[0].parent.exists()
    if provider_fails:
        assert at.error
        assert not at.metric
    else:
        assert "not been independently verified" in at.info[0].value
        assert any("Screenshot 2" in caption.value for caption in at.caption)
        at.file_uploader[0].set_value([
            ("first.png", inputs[1], "image/png"), ("second.png", inputs[0], "image/png"),
        ]).run()
        assert "earlier input" in at.warning[0].value
        fake_audits.audit_images.assert_called_once()


def test_invalid_and_oversized_screenshots_do_not_reach_auditor(fake_audits, monkeypatch, tmp_path):
    monkeypatch.setattr(app, "MAX_IMAGE_BYTES", 1024 * 1024)
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    at = AppTest.from_file(APP).run()
    at.radio[0].set_value("Screenshots").run()
    at.file_uploader[0].set_value(("bad.png", b"invalid image", "image/png"))
    at.button(key="analyze_images").click().run()
    assert at.error[0].value == "Check the screenshot selection."
    assert "Invalid or corrupted image file." in [item.value for item in at.text]
    assert not at.get("image")
    assert not list(tmp_path.glob("dpa-screens-*"))
    fake_audits.audit_images.assert_not_called()

    with pytest.raises(AuditError, match="exceeds 1 MiB"):
        with app.staged_screenshots([BytesIO(b"x" * (1024 * 1024 + 1))]):
            pytest.fail("Oversized input should not reach the preview")
    assert not list(tmp_path.glob("dpa-screens-*"))
