"""Streamlit interface for the production Dark Pattern Auditor."""

from contextlib import contextmanager
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from dotenv import load_dotenv
from PIL import Image
import streamlit as st
from streamlit.errors import StreamlitSecretNotFoundError

from exceptions import AuditError
from image_processing.loader import (
    MAX_AUDIT_IMAGE_BYTES,
    MAX_IMAGE_BYTES,
    MAX_IMAGE_HEIGHT,
    MAX_IMAGE_PIXELS,
    MAX_IMAGE_WIDTH,
    MIB,
    load_images,
)
from model_reliability import ProviderCallError, error_details


MAX_TEXT_CHARS = 12_000
GUIDELINES_URL = (
    "https://consumeraffairs.gov.in/public/upload/files/"
    "The%20Guidelines%20for%20Prevention%20and%20Regulation%20of%20Dark%20Patterns%2C%202023_1732705993.pdf"
)
SAMPLE_TEXT = (
    "Checkout · Wireless headphones ₹2,000\n"
    "Only 2 left! This offer ends in 04:59.\n"
    "Travel cover ₹199 was added to your basket automatically.\n"
    "No thanks, I'll risk losing my entire order.\n"
    "Total payable ₹2,199"
)
NO_CREDENTIALS = "Gemini is not configured. Ask the app operator to set GEMINI_API_KEY or GOOGLE_API_KEY."
STATUS_LABELS = {"supported": "Supported", "requires_verification": "Requires verification"}
EVIDENCE_METHODS = {"exact_text_match": "Exact match in submitted text", "model_extracted": "Model-extracted"}
PROVIDER_MESSAGES = {
    "long_window_quota": "The Gemini quota is exhausted. Try again after it resets or contact the app operator.",
    "rate_limit": "Gemini is rate-limiting requests. Wait a moment before trying again.",
    "timeout": "Gemini took too long to respond. Try again or submit a shorter input.",
    "provider_transient": "Gemini is temporarily unavailable. Try again in a moment.",
    "structured_output": "Gemini returned an unreadable response. Try analyzing the input again.",
}


@contextmanager
def staged_screenshots(uploads):
    """Stage bounded uploads in order and validate before previews or model calls."""
    if not 1 <= len(uploads) <= 5:
        raise AuditError("image_validation", "Choose between one and five screenshots.")

    fingerprint = sha256()
    with TemporaryDirectory(prefix="dpa-screens-") as directory:
        paths = []
        remaining = MAX_AUDIT_IMAGE_BYTES
        for index, upload in enumerate(uploads, start=1):
            # A buffer view measures the actual contents without copying or
            # trusting the upload's filename, reported size or stream position.
            with upload.getbuffer() as content:
                size = len(content)
                if size > MAX_IMAGE_BYTES:
                    raise AuditError("image_validation", f"Screenshot {index} exceeds {MAX_IMAGE_BYTES // MIB} MiB.")
                if size > remaining:
                    raise AuditError("image_validation", f"The screenshots exceed {MAX_AUDIT_IMAGE_BYTES // MIB} MiB combined.")
                remaining -= size
                fingerprint.update(size.to_bytes(8, "big"))
                fingerprint.update(content)
                path = Path(directory) / f"screen-{index}.upload"
                path.write_bytes(content)
                paths.append(path)
        # The same loader detects the actual format and validates dimensions,
        # integrity and frame count. The audit will use the original bytes.
        load_images(paths)
        yield paths, fingerprint.hexdigest()


def preview_image(path):
    """Build a memory-only thumbnail from an already validated screenshot."""
    with Image.open(path) as image, BytesIO() as buffer:
        image.thumbnail((480, 320))
        image.convert("RGBA").save(buffer, format="PNG")
        return buffer.getvalue()


def audit_error_message(error):
    # The reliability layer carries the normalized terminal failure through
    # AuditError.__cause__. Read the category without displaying provider data.
    cause = error
    while cause is not None:
        if isinstance(cause, ProviderCallError):
            category = cause.details["error_category"]
            break
        cause = cause.__cause__
    else:
        category = error_details(error)["error_category"]
    if category in PROVIDER_MESSAGES:
        return PROVIDER_MESSAGES[category]
    if category in {"invalid_request", "request_error", "provider_error"}:
        return "Gemini could not complete the request. If this continues, contact the app operator."
    return "The audit could not be completed. Try again or contact the app operator if the problem continues."


def provider_key_configured():
    load_dotenv()
    names = ("GEMINI_API_KEY", "GOOGLE_API_KEY")
    if any(os.getenv(name) for name in names):
        return True
    try:
        # Accessing Streamlit secrets loads root-level keys into the environment.
        return any(st.secrets.get(name) for name in names)
    except StreamlitSecretNotFoundError:
        return False


def run_audit(mode, audit_input, identity, label):
    if not provider_key_configured():
        st.error(NO_CREDENTIALS)
        return

    st.session_state["failed_input"] = identity
    try:
        with st.spinner("Analyzing the interface…"):
            # Import on submission so the screen can render before Gemini is configured.
            from main import audit_images, audit_text

            report = audit_text(audit_input) if mode == "text" else audit_images(audit_input)
    except AuditError as error:
        if error.stage in {"input_validation", "image_validation"}:
            st.error("Check the audit input and try again.")
            st.text(error.message)
        else:
            st.error(audit_error_message(error))
    except Exception:
        st.error("The audit could not be completed. If this continues, contact the app operator.")
    else:
        st.session_state["completed_audit"] = (identity, label, report)
        st.session_state.pop("failed_input", None)


def load_sample():
    st.session_state["audit_text_input"] = SAMPLE_TEXT


def text_input():
    st.caption("Paste interface text from a checkout, sign-up, cancellation flow, or other digital journey.")
    st.button("Load synthetic sample", on_click=load_sample, key="load_sample")
    text = st.text_area(
        "Interface text", key="audit_text_input", max_chars=MAX_TEXT_CHARS, height=220,
        placeholder="Paste the interface text here…",
    )
    st.caption(f"{len(text):,} / {MAX_TEXT_CHARS:,} characters")
    identity = ("text", sha256(text.encode("utf-8")).hexdigest())
    if st.button("Analyze Interface", type="primary", key="analyze_text"):
        if not text.strip():
            st.error("Enter interface text before analyzing.")
        elif len(text) > MAX_TEXT_CHARS:
            st.error(f"Shorten the text to {MAX_TEXT_CHARS:,} characters or fewer.")
        else:
            run_audit("text", text, identity, f"Text · {len(text):,} characters")
    return identity


def screenshot_input():
    st.caption("Choose one to five screenshots in journey order, from the first screen to the last.")
    st.caption(
        f"Static PNG, JPEG or WebP · {MAX_IMAGE_BYTES // MIB} MiB each · "
        f"{MAX_AUDIT_IMAGE_BYTES // MIB} MiB combined · "
        f"Up to {MAX_IMAGE_WIDTH:,} × {MAX_IMAGE_HEIGHT:,} pixels and {MAX_IMAGE_PIXELS:,} pixels total per image"
    )
    uploads = st.file_uploader(
        "Screenshots", type=["png", "jpg", "jpeg", "webp"], accept_multiple_files=True,
        max_upload_size=MAX_IMAGE_BYTES // MIB, key="audit_screenshots",
    )
    preview_area = st.container()
    submitted = st.button("Analyze Interface", type="primary", key="analyze_images")
    if not uploads:
        if submitted:
            st.error("Choose at least one screenshot before analyzing.")
        return None

    try:
        with staged_screenshots(uploads) as (paths, digest):
            identity = ("image", digest)
            with preview_area:
                st.caption("The numbers below show the order used in the audit. Add the files one at a time if you need to control that order.")
                for offset in range(0, len(paths), 3):
                    group = paths[offset:offset + 3]
                    columns = st.columns(3)
                    for index, (column, path) in enumerate(zip(columns, group), start=offset + 1):
                        column.image(preview_image(path), caption=f"Screenshot {index}", width="stretch")
            if submitted:
                count = len(paths)
                run_audit("image", paths, identity, f"Screenshots · {count} {'screen' if count == 1 else 'screens'}")
            return identity
    except AuditError as error:
        st.error("Check the screenshot selection.")
        st.text(error.message)
    except OSError:
        st.error("The screenshots could not be prepared. Try selecting the files again.")
    return None


def render_finding(finding):
    with st.container(border=True, key=f"finding-{finding.finding_id}"):
        heading, status = st.columns([3, 2])
        heading.text(f"{finding.finding_id} · {finding.pattern_name}")
        heading.text(finding.clause)
        status.badge(
            STATUS_LABELS[finding.evidence_status],
            color="green" if finding.evidence_status == "supported" else "orange",
        )
        status.caption(f"{finding.confidence.capitalize()} confidence")

        st.markdown("**Extracted evidence**")
        for evidence in finding.evidence:
            details = [evidence.evidence_type.capitalize(), EVIDENCE_METHODS[evidence.verification_method]]
            if evidence.source_screen is not None:
                details.append(f"Screenshot {evidence.source_screen}")
            st.caption(" · ".join(details))
            st.text(evidence.content)

        st.markdown("**Reasoning**")
        st.text(finding.reasoning)
        st.markdown("**Missing evidence**")
        if finding.missing_evidence:
            for item in finding.missing_evidence:
                st.text(item)
        else:
            st.caption("None listed in this report.")
        st.markdown("**Suggested design improvement**")
        st.text(finding.suggested_fix)


def render_report(active_identity):
    completed = st.session_state.get("completed_audit")
    if completed is None:
        return
    identity, label, report = completed

    st.divider()
    st.header("Audit report")
    if identity != active_identity:
        st.warning("This report is for an earlier input. Analyze the current input to update it.")
    elif st.session_state.get("failed_input") == identity:
        st.warning("The latest attempt failed. This is the last completed report for this input.")
    st.caption(label)
    st.text(f"Audit ID {report.report_id} · Created {report.created_at}")
    st.download_button(
        "Download JSON report", data=report.model_dump_json(indent=2),
        file_name="dark-pattern-audit.json", mime="application/json", on_click="ignore",
    )

    summary = report.summary
    for column, (name, value) in zip(st.columns(2), (
        ("Potential findings", summary.total_findings),
        ("Unique patterns", summary.unique_patterns),
    )):
        column.metric(name, value, border=True)
    for column, (name, value) in zip(st.columns(2), (
        ("Supported findings", summary.supported_findings),
        ("Require verification", summary.requires_verification),
    )):
        column.metric(name, value, border=True)
    st.caption("Supported findings have evidence in the submission. They do not establish a legal violation.")
    if report.input_type in {"image", "mixed"}:
        st.info("Screenshot observations were extracted by a model and have not been independently verified.")
    if report.findings:
        st.subheader("Findings")
        for finding in report.findings:
            render_finding(finding)
    else:
        st.info("No potential dark patterns were identified in the supplied input. This does not establish compliance.")
    with st.expander("Technical details"):
        st.text(f"Rejected observations: {summary.rejected_elements}")
        st.text(f"Rejected classifications: {summary.rejected_matches}")
        st.text(report.disclaimer)


def main():
    st.set_page_config(page_title="Dark Pattern Auditor", layout="wide")
    st.html("""
    <style>
      .stMainBlockContainer { max-width: 76rem; padding-top: 3.5rem; }
      .st-key-audit_intro h1 { font-size: clamp(2.5rem, 5.8vw, 4.3rem); line-height: 1.06; }
      .st-key-audit_intro p { max-width: 44rem; }
      .st-key-audit_intro h3 { font-size: 1.5rem; font-weight: 550; }
      .st-key-audit_intro { border-bottom: 1px solid #aabcb1; padding-bottom: 1.25rem; }
      [data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p { color: #465c50; }
      [data-testid="stText"] { white-space: pre-wrap; overflow-wrap: anywhere; }
      div[class*="st-key-finding-"] [data-testid="stHorizontalBlock"] [data-testid="stText"]:first-child {
        font-weight: 650;
      }
      @media (max-width: 640px) { .stMainBlockContainer { padding-top: 2rem; } }
    </style>
    """)
    with st.container(key="audit_intro"):
        st.title("Dark Pattern Auditor")
        st.subheader("Understand the design. Question the manipulation.")
        st.write("Screen digital interfaces for potential dark patterns under India’s CCPA Guidelines, 2023.")

    inputs, guidance = st.columns([2, 1], gap="large")
    with inputs, st.container(border=True):
        st.header("Audit an interface")
        mode = st.radio("Input type", ["Text", "Screenshots"], horizontal=True, key="audit_mode")
        st.caption(
            "Analyzing sends your text or screenshots to Google’s external Gemini API. "
            "Remove personal information, credentials, payment details, and other sensitive information before submitting."
        )
        identity = text_input() if mode == "Text" else screenshot_input()

    with guidance:
        with st.container(border=True):
            st.subheader("How to use the report")
            st.write("Review the evidence behind each finding and check what still needs verification.")
            st.write("This automated screening tool does not provide legal advice or determine legal compliance.")
        with st.expander("Methodology and legal reference"):
            st.markdown(
                "1. Detect suspicious elements.\n"
                "2. Validate extracted evidence.\n"
                "3. Classify using all 13 canonical legal definitions.\n"
                "4. Validate legal references and apply uncertainty safeguards.\n"
                "5. Deduplicate findings.\n"
                "6. Generate the audit report."
            )
            st.link_button("Read the official CCPA guidelines", GUIDELINES_URL)

    render_report(identity)


if __name__ == "__main__":
    main()
