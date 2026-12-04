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


class LiveServices:
    def __init__(self, budget, index_directory, documents, index_checkpoint):
        self.budget = budget
        self.index_directory = index_directory
        self.documents = documents
        self.index_checkpoint = index_checkpoint
        self.models = {}
        self.store = None
        self.embedding_client = None
        self.expected_reported_models = {}

    def generate(self, stage, schema, prompt, telemetry):
        from langchain_google_genai import ChatGoogleGenerativeAI
        from langsmith import tracing_context

        settings = CHAT_SETTINGS[stage]
        for attempt in range(1, CHAT_ATTEMPTS + 1):
            self.budget.check()
            timeout = min(self.budget.request_timeout, self.budget.remaining())
            model = self.models.get(stage) if timeout == self.budget.request_timeout else None
            if model is None:
                model = ChatGoogleGenerativeAI(
                    **settings, timeout=max(0.001, timeout), max_retries=1, vertexai=False,
                ).with_structured_output(schema, include_raw=True)
                if timeout == self.budget.request_timeout:
                    self.models[stage] = model
            self.budget.reserve()
            row = {"kind": "chat", "stage": stage, "model": settings["model"],
                   "requested_model": settings["model"], "reported_model": None, "attempt": attempt}
            telemetry.attempts.append(row)
            try:
                with tracing_context(enabled=False):
                    response = model.invoke(prompt)
                raw = response["raw"]
                row.update(response_details(settings["model"], raw))
                for warning in row.get("warnings", []):
                    event(logging.WARNING, "model_identity_mismatch", stage=stage, **{
                        k: v for k, v in warning.items() if k != "code"
                    })
                _record_usage(row, getattr(raw, "usage_metadata", None), telemetry.pricing)
                result = parsed_response(response)
                expected = self.expected_reported_models.get(stage)
                reported = (row.get("reported_model") or "").removeprefix("models/")
                if expected and reported != expected:
                    raise ExperimentMismatch(f"Recovery provider model differs or is unavailable for {stage}.")
                row["outcome"] = "parsed"
                return result
            except Exception as error:
                row.update(outcome="error", **error_details(error))
                if not row["retryable"] or attempt == CHAT_ATTEMPTS:
                    raise
                if row["retry_after_s"] is None:
                    self.budget.backoff(attempt)
                else:
                    self.budget.backoff(attempt, row["retry_after_s"])

    def _open_index(self):
        from chromadb.config import Settings
        from langchain_chroma import Chroma

        if not (Path(self.index_directory) / "chroma.sqlite3").is_file():
            raise FileNotFoundError("Build the production legal index before benchmarking RAG.")
        store = Chroma(
            collection_name=COLLECTION, persist_directory=str(self.index_directory),
            create_collection_if_not_exists=False,
            client_settings=Settings(anonymized_telemetry=False, chroma_otel_granularity="none",
                                     chroma_otel_collection_endpoint=""),
        )
        rows = store.get(include=["documents", "metadatas", "embeddings"])
        expected = {d.metadata["pattern_id"]: (d.page_content, d.metadata) for d in self.documents}
        actual = dict(zip(rows["ids"], zip(rows["documents"], rows["metadatas"], strict=True), strict=True))
        if actual != expected or rows["embeddings"] is None:
            raise ExperimentMismatch("The existing legal index does not match the canonical corpus.")
        digest = hashlib.sha256()
        for identifier, vector in sorted(zip(rows["ids"], rows["embeddings"], strict=True)):
            digest.update(identifier.encode())
            digest.update(vector.tobytes())
        # Chroma exposes this collection configuration through its collection.
        config = store._collection.configuration_json
        digest.update(json.dumps(config, sort_keys=True, default=str).encode())
        self.index_checkpoint({"collection": COLLECTION, "logical_index_sha256": digest.hexdigest()})
        return store

    def retrieve(self, query, k, telemetry):
        from google import genai
        from google.genai.types import EmbedContentConfig, HttpOptions, HttpRetryOptions

        if self.store is None:
            self.store = self._open_index()
        if self.embedding_client is None:
            self.embedding_client = genai.Client(vertexai=False)

        timeout = self.budget.reserve()
        row = {"kind": "embedding", "stage": "retrieval", "model": EMBEDDING_MODEL, "attempt": 1}
        telemetry.attempts.append(row)
        try:
            response = self.embedding_client.models.embed_content(
                model=EMBEDDING_MODEL, contents=query,
                config=EmbedContentConfig(
                    task_type="RETRIEVAL_QUERY",
                    http_options=HttpOptions(timeout=max(1, int(timeout * 1000)), retry_options=HttpRetryOptions(attempts=1)),
                ),
            )
            usage = getattr(response, "usage_metadata", None)
            tokens = getattr(usage, "prompt_token_count", None)
            row["input_tokens"] = tokens if type(tokens) is int and tokens >= 0 else None
            rates = telemetry.pricing.get(EMBEDDING_MODEL, {})
            rate = rates.get("per_request")
            if rate is None and row["input_tokens"] is not None and "input" in rates:
                rate = rates["input"] * row["input_tokens"] / 1_000_000
            row.update(outcome="embedded", estimated_cost_inr=rate)
            vector = response.embeddings[0].values
            return self.store.similarity_search_by_vector_with_relevance_scores(vector, k=k)
        except Exception as error:
            row.update(outcome="error", **error_details(error))
            raise
