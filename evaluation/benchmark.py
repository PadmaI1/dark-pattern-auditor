"""Run or plan comparable Dark Pattern Auditor benchmarks."""

import argparse
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
from importlib.metadata import version
import json
from math import isfinite
import os
from pathlib import Path
import re
import tempfile
from uuid import uuid4

from evaluation.benchmark_pipeline import APPROACHES, ORACLE, audit, detect
from evaluation.benchmark_services import (
    CHAT_ATTEMPTS, CHAT_SETTINGS, COLLECTION, BudgetExhausted, ExperimentMismatch, LiveServices, RequestBudget,
)
from evaluation.dataset import DATASET, GUIDELINES, ROOT, load_dataset
from evaluation.metrics import AuditPrediction, RetrievalQuery, evaluate, evaluate_retrieval
from model_settings import EMBEDDING_MODEL
from evaluation.recovery import recovery_source

PROJECT = ROOT.parent
VERSIONED_FILES = (
    "model_settings.py", "main.py", "detection/detector.py", "detection/image_detector.py",
    "classification/classifier.py", "legal/knowledge_base.py", "validation/validator.py",
    "reports/report.py", "reports/deduplication.py", "reports/remediation.py",
    "image_processing/context.py", "image_processing/loader.py", "evaluation/benchmark.py",
    "evaluation/benchmark_pipeline.py", "evaluation/benchmark_services.py", "evaluation/metrics.py",
    "evaluation/dataset.py", "model_reliability.py", "evaluation/recovery.py",
)
QUERY_DEFAULT = "evidence_plus_explanation"
SECRET_PATTERN = re.compile(r"AIza[A-Za-z0-9_-]{35}|data:image/[^;\s]+;base64,[A-Za-z0-9+/=]+", re.I)
SIGNATURE = re.compile(r"[0-9a-f]{64}")


def _utc_now():
    return datetime.now(timezone.utc).isoformat()


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path, payload):
    """Write private, atomic checkpoints so an interrupted write leaves prior state intact."""
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
        try:
            json.dump(payload, handle, ensure_ascii=False, allow_nan=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def _sanitize(value):
    if isinstance(value, str):
        value = SECRET_PATTERN.sub("[redacted]", value)
        for name in ("GOOGLE_API_KEY", "GEMINI_API_KEY"):
            key = os.environ.get(name, "")
            if len(key) >= 8:
                value = value.replace(key, "[redacted]")
        return value
    if isinstance(value, list):
        return [_sanitize(item) for item in value]
    if isinstance(value, dict):
        return {key: _sanitize(item) for key, item in value.items()}
    return value


@contextmanager
def _run_lock(directory):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(directory / ".lock", os.O_CREAT | os.O_RDWR, 0o600)
    with os.fdopen(fd, "w") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("Another invocation holds the run directory lock.") from None
        yield


def _pricing(path):
    if path is None:
        return {}
    rates = _read(path)
    if not isinstance(rates, dict):
        raise ValueError("Pricing must be an object keyed by model ID.")
    chat_models = {settings["model"] for settings in CHAT_SETTINGS.values()}
    for model, items in rates.items():
        keysets = ([{"input"}, {"per_request"}] if model == EMBEDDING_MODEL
                   else [{"input", "output"}] if model in chat_models else [])
        if not isinstance(items, dict) or items.keys() not in keysets or any(
            type(n) not in (int, float) or not isfinite(n) or n < 0 for n in items.values()
        ):
            raise ValueError("Invalid pricing entry. See the evaluation README for its schema.")
    return rates


def _alignment(path, examples):
    if path is None:
        return {}
    payload = _read(path)
    if not isinstance(payload, dict):
        raise ValueError("Alignment must be an object keyed by example ID.")
    references = {e.example_id: {f.pattern_id for f in e.expected_findings} for e in examples}
    for identifier, elements in payload.items():
        if identifier not in references or not isinstance(elements, dict):
            raise ValueError("Alignment includes an unknown example or invalid element map.")
        for fingerprint, patterns in elements.items():
            if not SIGNATURE.fullmatch(fingerprint) or not isinstance(patterns, list) or any(
                not isinstance(pattern, str) or pattern not in references[identifier] for pattern in patterns
            ):
                raise ValueError("Alignment must link an observation fingerprint to existing reference IDs.")
    return payload


def _plan(args):
    data_hash = _sha(DATASET)
    examples = load_dataset()
    alignment = _alignment(args.alignment, examples)
    eligible = [
        e for e in examples if e.split == args.split and (not args.modality or e.input_type == args.modality)
        and (args.include_pending or e.review_status == "reviewed")
    ]
    selected = eligible[:args.limit]
    screenshot_hashes = {}
    for example in selected:
        for name in example.screenshot_paths:
            path = ROOT / name
            if path.resolve().parent != (ROOT / "screenshots").resolve() or path.suffix != ".png":
                raise ValueError("Invalid benchmark screenshot asset path.")
            screenshot_hashes[name] = _sha(path)
    configuration = {
        "dataset_sha256": data_hash, "screenshot_sha256": screenshot_hashes,
        "legal_corpus_sha256": _sha(GUIDELINES), "dependency_lock_sha256": _sha(PROJECT / "uv.lock"),
        "code_sha256": {name: _sha(PROJECT / name) for name in VERSIONED_FILES},
        "installed_versions": {name: version(name) for name in (
            "langchain-core", "langchain-google-genai", "langchain-chroma", "chromadb",
            "google-genai", "pydantic", "pillow",
        )},
        "models": CHAT_SETTINGS, "embedding_model": EMBEDDING_MODEL, "provider_backend": "gemini_developer_api",
        "chat_attempt_limit": CHAT_ATTEMPTS, "embedding_attempt_limit": 1, "request_timeout_s": args.timeout,
        "retry_policy": "bounded_provider_errors_v1",
        "structured_output": "langchain_default_with_raw_usage",
        "split": args.split, "modality": args.modality, "limit": args.limit,
        "approaches": list(dict.fromkeys(args.approach or APPROACHES)),
        "detection_mode": args.detection_mode, "reviewed_only": not args.include_pending,
        "example_ids": [e.example_id for e in selected],
        "provisional": any(e.review_status == "pending" for e in selected),
        "query_mode": args.query_mode, "top_k": args.top_k, "pricing": _pricing(args.pricing),
        "index_directory": str(args.index_directory.resolve()), "collection": COLLECTION,
        "alignment_sha256": _sha(args.alignment) if args.alignment else None,
        "oracle": args.oracle,
    }
    return configuration, selected, alignment


