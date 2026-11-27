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


def retry_delay(attempt, retry_after):
    return max(min(8.0, 2 ** (attempt - 1) + random.random()), retry_after or 0.0)


def response_details(requested, raw):
    # Retain the actual metadata identifier when it has the shape of a model ID.
    reported = (getattr(raw, "response_metadata", None) or {}).get("model_name")
    secrets = {os.environ.get(name) for name in ("GOOGLE_API_KEY", "GEMINI_API_KEY")}
    if (not isinstance(reported, str) or not _SAFE_MODEL.fullmatch(reported)
            or reported in secrets or re.search(r"AIza[A-Za-z0-9_-]{35}", reported)):
        reported = None
    details = {"requested_model": requested, "reported_model": reported}
    if reported and requested.removeprefix("models/") != reported.removeprefix("models/"):
        details["warnings"] = [{"code": "model_identity_mismatch", **details}]
    usage = getattr(raw, "usage_metadata", None) or {}
    for key in ("input_tokens", "output_tokens", "total_tokens"):
        value = usage.get(key)
        details[key] = value if type(value) is int and value >= 0 else None
    return details


def parsed_response(response):
    if response["parsing_error"] is not None or response["parsed"] is None:
        raise StructuredOutputError("Provider response failed structured output validation.") from response["parsing_error"]
    return response["parsed"]


def event(level, name, **fields):
    payload = {"event": name, "audit_id": _audit_id.get(), **fields}
    log.log(level, "%s", payload, extra={"audit_event": payload})


def observe_audit(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        token = _audit_id.set(str(uuid4()))
        outcome = "failed"
        report_id = None
        started = monotonic()
        try:
            result = function(*args, **kwargs)
            report_id = getattr(result, "report_id", None)
            outcome = "success"
            return result
        finally:
            event(logging.INFO, "audit_finished", outcome=outcome, report_id=report_id,
                  latency_ms=(monotonic() - started) * 1000)
            _audit_id.reset(token)
    return wrapped



def stage_call(stage, function, *args, **kwargs):
    started = monotonic()
    outcome = "failed"
    try:
        result = function(*args, **kwargs)
        outcome = "success"
        return result
    finally:
        event(logging.INFO, "stage_finished", stage=stage, outcome=outcome,
              latency_ms=(monotonic() - started) * 1000)


class ReliableChat:
    """Production structured client with exactly one retry layer."""

    def __init__(self, model, schema, stage):
        self.runnable = model.with_structured_output(schema, include_raw=True)
        self.model = model.model
        self.stage = stage

    def invoke(self, prompt):
        started = monotonic()
        for attempt in range(1, CHAT_ATTEMPTS + 1):
            attempt_started = monotonic()
            details = {"requested_model": self.model, "reported_model": None}
            failure = None
            try:
                with tracing_context(enabled=False):
                    response = self.runnable.invoke(prompt)
                details = response_details(self.model, response["raw"])
                for warning in details.get("warnings", []):
                    event(logging.WARNING, "model_identity_mismatch", stage=self.stage, **{
                        k: v for k, v in warning.items() if k != "code"
                    })
                return parsed_response(response)
            except Exception as error:
                failure = error_details(error)
                if not failure["retryable"] or attempt == CHAT_ATTEMPTS:
                    raise ProviderCallError(failure) from None
                delay = retry_delay(attempt, failure["retry_after_s"])
                if monotonic() - started + delay + CHAT_TIMEOUT >= PRODUCTION_RETRY_BUDGET:
                    raise ProviderCallError(failure) from None
            finally:
                event(logging.WARNING if failure else logging.INFO, "model_attempt",
                      stage=self.stage, attempt=attempt, retries=attempt - 1,
                      outcome="error" if failure else "parsed", error=failure,
                      latency_ms=(monotonic() - attempt_started) * 1000, **details)
            sleep(delay)
