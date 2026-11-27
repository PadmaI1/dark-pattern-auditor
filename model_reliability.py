"""Safe Gemini attempt metadata and a shared retry policy."""

from contextvars import ContextVar
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from functools import wraps
import logging
import os
from math import isfinite
import random
import re
from time import monotonic, sleep
from uuid import uuid4

from httpx import TimeoutException
from httpx2 import TimeoutException as SDKTimeoutException
from langsmith import tracing_context

CHAT_ATTEMPTS = 3
CHAT_TIMEOUT = 30
PRODUCTION_RETRY_BUDGET = 90
log = logging.getLogger("dark_pattern_auditor")
_audit_id = ContextVar("audit_id", default=None)
_SAFE_MODEL = re.compile(r"(?:models/)?[A-Za-z0-9][A-Za-z0-9._-]{0,99}")
_LONG_WINDOW = re.compile(r"per[_ -]?(day|week|month)|daily|weekly|monthly", re.I)
_REASONS = frozenset({
    "RESOURCE_EXHAUSTED", "RATE_LIMIT_EXCEEDED", "QUOTA_EXCEEDED",
    "DAILY_LIMIT_EXCEEDED", "WEEKLY_LIMIT_EXCEEDED", "MONTHLY_LIMIT_EXCEEDED",
    "INVALID_ARGUMENT", "FAILED_PRECONDITION", "UNAUTHENTICATED", "PERMISSION_DENIED",
    "NOT_FOUND", "DEADLINE_EXCEEDED", "UNAVAILABLE", "INTERNAL", "ABORTED", "OVERLOADED",
})


class ProviderCallError(RuntimeError):
    """Safe terminal failure for production callers."""

    def __init__(self, details):
        self.details = details
        super().__init__(f"Model call failed ({details['error_category']}).")


class StructuredOutputError(ValueError):
    """Missing or invalid output after a successful provider response."""


def _chain(error):
    seen = set()
    while error is not None and id(error) not in seen:
        yield error
        seen.add(id(error))
        error = error.__cause__


def _retry_after(value):
    if value is None:
        return None
    try:
        if isinstance(value, str) and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?s", value):
            value = value[:-1]
        try:
            delay = float(value)
        except ValueError:
            delay = (parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds()
        return max(0.0, delay) if isfinite(delay) else None
    except (TypeError, ValueError, OverflowError):
        return None


def error_details(error):
    """Use known status/reason fields only. Never serialize exception messages or headers."""
    status = reason = None
    retry_hints = []
    long_window = False
    timeout = False
    for cause in _chain(error):
        timeout |= isinstance(cause, (TimeoutError, TimeoutException, SDKTimeoutException))
        response = getattr(cause, "response", None)
        for value in (getattr(cause, "code", None), getattr(response, "status_code", None)):
            if status is None and type(value) is int and 400 <= value < 600:
                status = value
        headers = getattr(response, "headers", None)
        if headers is not None:
            retry_hints.append(_retry_after(headers.get("Retry-After", headers.get("retry-after"))))
        payload = getattr(cause, "details", None)
        payload = payload.get("error", payload) if isinstance(payload, dict) else {}
        if not isinstance(payload, dict):
            continue
        provider_details = payload.get("details")
        for detail in provider_details if isinstance(provider_details, list) else []:
            if not isinstance(detail, dict):
                continue
            code = detail.get("reason")
            if isinstance(code, str) and code in _REASONS:
                reason = reason or code
                long_window |= code in {"DAILY_LIMIT_EXCEEDED", "WEEKLY_LIMIT_EXCEEDED", "MONTHLY_LIMIT_EXCEEDED"}
            retry_hints.append(_retry_after(detail.get("retryDelay")))
            violations = detail.get("violations")
            for violation in violations if isinstance(violations, list) else []:
                if isinstance(violation, dict):
                    long_window |= any(_LONG_WINDOW.search(str(violation.get(k, ""))) is not None
                                       for k in ("quotaId", "quotaMetric"))
        for code in (getattr(cause, "status", None), payload.get("status")):
            if isinstance(code, str) and code in _REASONS:
                reason = reason or code
    if status == 429:
        category = "long_window_quota" if long_window else "rate_limit"
    elif timeout or status == 408 or (status is None and reason == "DEADLINE_EXCEEDED"):
        category = "timeout"
    elif status in {500, 502, 503, 504}:
        category = "provider_transient"
    elif status is not None and 400 <= status < 500:
        category = "invalid_request" if status in {400, 422} else "request_error"
    elif status is not None:
        category = "provider_error"
    elif isinstance(error, StructuredOutputError):
        category = "structured_output"
    else:
        category = "unknown"
    return {
        "error_type": type(error).__name__, "http_status": status, "provider_reason": reason,
        "retry_after_s": max((x for x in retry_hints if x is not None), default=None),
        "error_category": category,
        "retryable": category in {"rate_limit", "timeout", "provider_transient", "structured_output"},
    }


