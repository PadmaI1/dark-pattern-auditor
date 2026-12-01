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


