"""Bounded, observable provider calls for the benchmark only."""

from collections import Counter
from contextlib import contextmanager
import hashlib
import json
import logging
from pathlib import Path
from time import monotonic, sleep

from evaluation.metrics import Measurements
from model_reliability import CHAT_ATTEMPTS, error_details, event, parsed_response, response_details, retry_delay
from model_settings import CLASSIFICATION, DEDUPLICATION, EMBEDDING_MODEL, IMAGE_DETECTION, TEXT_DETECTION

CHAT_SETTINGS = {
    "text_detection": TEXT_DETECTION,
    "image_detection": IMAGE_DETECTION,
    "classification": CLASSIFICATION,
    "deduplication": DEDUPLICATION,
}
EMBEDDING_ATTEMPTS = 1
COLLECTION = "dark_pattern_legal_knowledge"


class BudgetExhausted(Exception):
    pass


class ExperimentMismatch(ValueError):
    pass


class RequestBudget:
    def __init__(self, max_requests, max_seconds, request_timeout):
        self.max_requests = max_requests
        self.deadline = monotonic() + max_seconds
        self.request_timeout = request_timeout
        self.requests = 0

    def remaining(self):
        return self.deadline - monotonic()

    def check_time(self):
        if self.remaining() < 0.001:
            raise BudgetExhausted("execution_budget")

    def check(self):
        if self.requests >= self.max_requests:
            raise BudgetExhausted("request_budget")
        self.check_time()

    def reserve(self):
        self.check()
        self.requests += 1
        return min(self.request_timeout, self.remaining())

    def backoff(self, attempt, retry_after=None):
        self.check()
        delay = retry_delay(attempt, retry_after)
        if self.remaining() <= delay:
            raise BudgetExhausted("execution_budget")
        sleep(delay)


class Telemetry:
    def __init__(self, pricing):
        self.pricing = pricing
        self.started = monotonic()
        self.stages = Counter()
        self.attempts = []

    @contextmanager
    def measure(self, stage):
        started = monotonic()
        try:
            yield
        finally:
            self.stages[stage] += (monotonic() - started) * 1000

    def snapshot(self, *, end_to_end=False):
        chats = [row for row in self.attempts if row["kind"] == "chat"]
        embeddings = [row for row in self.attempts if row["kind"] == "embedding"]
        costs = [row.get("estimated_cost_inr") for row in self.attempts]
        payload = {
            "latency_ms": (monotonic() - self.started) * 1000 if end_to_end else None,
            "stage_latency_ms": dict(self.stages),
            "model_calls": len(chats),
            "embedding_requests": len(embeddings),
            "retries": sum(row["attempt"] > 1 for row in self.attempts),
            "estimated_cost_inr": sum(costs) if costs and all(x is not None for x in costs) else None,
        }
        # Chat usage and embedding usage differ by API. Record a chat total only
        # when each chat attempt reported the field, and leave embeddings separate.
        for field in ("input_tokens", "output_tokens", "total_tokens"):
            values = [row.get(field) for row in chats]
            payload[field] = sum(values) if values and all(x is not None for x in values) else None
        embedding_tokens = [row.get("input_tokens") for row in embeddings]
        payload["embedding_input_tokens"] = (
            sum(embedding_tokens) if embedding_tokens and all(x is not None for x in embedding_tokens) else None
        )
        return {"measurements": Measurements(**payload).model_dump(),
                "elapsed_ms": (monotonic() - self.started) * 1000,
                "attempts": self.attempts,
                "observed": {field: sum(row.get(field) is not None for row in chats)
                             for field in ("input_tokens", "output_tokens", "total_tokens")},
                "embedding_input_tokens_observed_attempts": sum(x is not None for x in embedding_tokens),
                "cost_observed_attempts": sum(v is not None for v in costs)}


def _record_usage(row, usage, pricing):
    for key in ("input_tokens", "output_tokens", "total_tokens"):
        value = (usage or {}).get(key)
        row[key] = value if type(value) is int and value >= 0 else None
    billed_model = row.get("reported_model") or ""
    rates = pricing.get(billed_model.removeprefix("models/"), {})
    if all(rates.get(k) is not None and row.get(f"{k}_tokens") is not None for k in ("input", "output")):
        row["estimated_cost_inr"] = sum(rates[k] * row[f"{k}_tokens"] for k in ("input", "output")) / 1_000_000


