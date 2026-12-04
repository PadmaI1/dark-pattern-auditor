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


def _example_rankings(examples, traces, alignment, top_k):
    """Fuse per-element rankings round-robin for descriptive example coverage."""
    queries = []
    by_id = {e.example_id: e for e in examples}
    for trace in traces:
        if trace["approach"] != "rag":
            continue
        example = by_id[trace["example_id"]]
        reference = {f.pattern_id for f in example.expected_findings}
        rankings = []
        fingerprints = Counter(row["fingerprint"] for row in trace["elements"])
        for element in trace["elements"]:
            retrieval = element.get("retrieval") or {}
            ranking = retrieval.get("ranking")
            if ranking is None:
                continue
            ordered = [entry["pattern_id"] for entry in ranking]
            rankings.append(ordered)
            relevant = alignment.get(example.example_id, {}).get(element["fingerprint"])
            if relevant is not None and fingerprints[element["fingerprint"]] == 1:
                queries.append(RetrievalQuery(
                    example_id=example.example_id, element_id=element["element_id"],
                    ranked_pattern_ids=ordered, relevant_pattern_ids=relevant,
                ))
        detection_has_no_candidates = (trace.get("detection") or {}).get("accepted") == []
        if rankings or detection_has_no_candidates:
            fused = dict.fromkeys(
                ranking[position] for position in range(max(map(len, rankings), default=0))
                for ranking in rankings if position < len(ranking)
            )
            queries.append(RetrievalQuery(
                example_id=example.example_id, ranked_pattern_ids=list(fused), relevant_pattern_ids=sorted(reference),
            ))
    scores = evaluate_retrieval(queries, ks=(1, 3, top_k))
    scores["examples_selected"] = len(examples)
    scores["elements_without_a_ranking"] = sum(
        (row.get("retrieval") or {}).get("ranking") is None
        for t in traces if t["approach"] == "rag" for row in t["elements"]
    )
    return scores


def _fraction(numerator, denominator):
    return {"numerator": numerator, "denominator": denominator,
            "value": numerator / denominator if denominator else None}


def _quality(examples, traces, approaches, reviewed_only):
    result = {}
    for view in ("raw", "final"):
        records = [AuditPrediction.model_validate(t[view]) for t in traces if t[view] is not None]
        scores = evaluate(examples, records, approaches=approaches, reviewed_only=reviewed_only, prediction_stage=view)
        if view == "final":
            expected = {e.example_id: {f.pattern_id for f in e.expected_findings} for e in examples}
            for approach, output in scores["approaches"].items():
                matches = sum(
                    {f.pattern_id for f in p.findings} == expected[p.example_id]
                    for p in records if p.approach == approach and p.findings is not None
                )
                coverage = output["overall"]["coverage"]
                output["end_to_end_exact_category_success"] = _fraction(matches, coverage["eligible"])
                output["audit_failure_rate"] = _fraction(coverage["failed"], coverage["eligible"])
        result[view] = scores
    return result


def _summarize(directory, manifest, examples, traces, alignment, stop, source_detections=None):
    config = manifest["configuration"]
    ordinary = [t for t in traces if t["approach"] != ORACLE]
    diagnostic = [t for t in traces if t["approach"] == ORACLE]
    effective_detections = dict(source_detections or {})
    effective_detections.update({p.stem.removeprefix("detection-"): _read(p)
                                 for p in directory.glob("detection-*.json")})
    shared = [trace["telemetry"] for trace in effective_detections.values()]
    shared_attempts = [attempt for row in shared for attempt in row["attempts"]]
    costs = [attempt.get("estimated_cost_inr") for attempt in shared_attempts]
    token_coverage = {}
    for key in ("input_tokens", "output_tokens", "total_tokens"):
        measured = [a[key] for a in shared_attempts if a.get(key) is not None]
        token_coverage[key] = {"observed_attempts": len(measured),
                               "total": sum(measured) if measured and len(measured) == len(shared_attempts) else None}
    output = {
        "run_id": manifest["run_id"], "provisional": config["provisional"], "stopped": stop,
        "detection_mode": config["detection_mode"], "recovery": manifest.get("recovery"),
        "quality": _quality(examples, ordinary, config["approaches"], config["reviewed_only"]),
        "retrieval_rag_only": _example_rankings(examples, ordinary, alignment, config["top_k"]),
        "shared_detection": {
            "cached_examples": len(shared), "model_calls": len(shared_attempts),
            "retries": sum(a["attempt"] > 1 for a in shared_attempts),
            "usage": token_coverage,
            "elapsed_ms": sum(row["elapsed_ms"] for row in shared) if shared else None,
            "cost_observed_attempts": sum(cost is not None for cost in costs),
            "estimated_cost_inr": sum(costs) if costs and all(cost is not None for cost in costs) else None,
        },
        "oracle_reference_informed_diagnostic": (
            {"quality": _quality(examples, diagnostic, [ORACLE], config["reviewed_only"]),
             "skipped": dict(Counter(t["diagnostic_skipped"] for t in diagnostic if t["diagnostic_skipped"]))}
            if config["oracle"] else None
        ),
    }
    _write(directory / "scores.json", output)


def _execute(args, config, examples, alignment, services_factory=LiveServices, recovery=None):
    from legal.knowledge_base import create_legal_documents, load_patterns

    directory = args.output
    previous, previous_detections, retry_keys, source_index, provenance = recovery or ({}, {}, set(), None, None)
    with _run_lock(directory):
        manifest_file = directory / "run.json"
        if args.resume:
            if not manifest_file.is_file():
                raise ValueError("No run manifest to resume.")
            manifest = _read(manifest_file)
            if manifest["configuration"] != config or manifest.get("recovery") != provenance:
                raise ExperimentMismatch("Resume configuration differs from the original run.")
        else:
            if manifest_file.exists() or any(p.name != ".lock" for p in directory.iterdir()):
                raise ValueError("Run directory is not empty. Use --resume or a new directory.")
            manifest = {"run_id": str(uuid4()), "created_at": _utc_now(), "configuration": config}
            if provenance:
                manifest["recovery"] = provenance
            _write(manifest_file, manifest)

        def verify_index(index):
            path = directory / "index.json"
            if source_index is not None and source_index != index:
                raise ExperimentMismatch("The local Chroma index differs from the recovery source.")
            if path.exists() and _read(path) != index:
                raise ExperimentMismatch("The local Chroma index changed since the first retrieval.")
            if not path.exists():
                _write(path, index)

        budget = RequestBudget(args.max_requests, args.max_seconds, args.timeout)
        documents = create_legal_documents(load_patterns())
        services = services_factory(budget, config["index_directory"], documents, verify_index)
        if provenance:
            services.expected_reported_models = provenance["expected_reported_models"]
        approaches = [*config["approaches"], *([ORACLE] if args.oracle else [])]
        stop = None
        active = None
        incompatibility = None
        attempt_file = directory / f"invocation-{uuid4().hex}.json"
        journal = {"run_id": manifest["run_id"], "started_at": _utc_now(),
                   "max_requests": args.max_requests, "max_seconds": args.max_seconds}
        _write(attempt_file, journal)
        try:
            for example in examples:
                pending = []
                for approach in approaches:
                    path = directory / f"{example.example_id}-{approach}.json"
                    if path.exists():
                        saved = _read(path)
                        if (saved["example_id"], saved["approach"]) != (example.example_id, approach):
                            raise ExperimentMismatch("Checkpoint identity mismatch.")
                    elif not provenance or (example.example_id, approach) in retry_keys:
                        pending.append((approach, path))
                if not pending:
                    continue
                shared = None
                if config["detection_mode"] == "shared":
                    path = directory / f"detection-{example.example_id}.json"
                    original_detection = previous_detections.get(example.example_id)
                    if path.exists():
                        shared = _read(path)
                    elif original_detection is not None and original_detection["error"] is None:
                        shared = original_detection
                    else:
                        budget.check()
                        active = {"example_id": example.example_id, "stage": "shared_detection"}
                        shared = detect(example, services, config["pricing"])
                        shared.update(run_id=manifest["run_id"], example_id=example.example_id)
                        shared = _sanitize(shared)
                        _write(path, shared)
                for approach, path in pending:
                    active = {"example_id": example.example_id, "approach": approach}
                    budget.check_time()
                    old = previous.get((example.example_id, approach))
                    cached = shared
                    if cached is None and old is not None:
                        former = old.get("detection")
                        if former and not former["error"]:
                            cached = former
                    trace = _sanitize(audit(
                        example, approach, services, documents, config, shared_detection=cached,
                        alignment=alignment.get(example.example_id) if approach == ORACLE else None,
                    ))
                    trace["run_id"] = manifest["run_id"]
                    if provenance:
                        trace["recovered_from_run_id"] = provenance["source_run_id"]
                        trace["detection_reused"] = cached is not None and cached.get("run_id") != manifest["run_id"]
                    _write(path, trace)
        except BudgetExhausted as error:
            stop = str(error)
            journal["interrupted_trace"] = _sanitize(getattr(error, "trace", None))
        except ExperimentMismatch as error:
            stop = "experiment_mismatch"
            incompatibility = error
            journal["interrupted_trace"] = _sanitize(getattr(error, "trace", None))
        except KeyboardInterrupt:
            stop = "interrupted"
        finally:
            journal.update(ended_at=_utc_now(), stopped=stop, active=active,
                           reserved_provider_attempts=budget.requests)
            _write(attempt_file, journal)

        # Include checkpoints later in the selection even if this invocation stopped early.
        traces = []
        for e in examples:
            for approach in approaches:
                path = directory / f"{e.example_id}-{approach}.json"
                if path.exists():
                    traces.append(_read(path))
                elif (e.example_id, approach) in previous:
                    traces.append(previous[e.example_id, approach])
        _summarize(directory, manifest, examples, traces, alignment, stop, previous_detections)
        if incompatibility:
            raise incompatibility
        return {"run_id": manifest["run_id"], "selected": len(examples), "checkpoints": len(traces),
                "stopped": stop, "scores": str(directory / "scores.json"), "provisional": config["provisional"]}


def _parser():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--execute", action="store_true", help="Allow metered Gemini API requests.")
    parser.add_argument("--split", choices=("development", "test"), default="development")
    parser.add_argument("--confirm-test", action="store_true")
    parser.add_argument("--modality", choices=("text", "image"))
    parser.add_argument("--limit", type=int)
    parser.add_argument("--include-pending", action="store_true")
    parser.add_argument("--approach", choices=APPROACHES, action="append")
    parser.add_argument("--detection-mode", choices=("shared", "independent"), default="shared")
    parser.add_argument("--top-k", type=int, default=3)
    parser.add_argument("--query-mode", choices=(QUERY_DEFAULT, "evidence_only"), default=QUERY_DEFAULT)
    parser.add_argument("--alignment", type=Path)
    parser.add_argument("--oracle", action="store_true")
    parser.add_argument("--pricing", type=Path)
    parser.add_argument("--index-directory", type=Path, default=PROJECT / "chroma_db")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--recover-from", type=Path, help="Retry only failed checkpoints from this original run.")
    parser.add_argument("--max-requests", type=int, default=30)
    parser.add_argument("--max-seconds", type=float, default=300)
    parser.add_argument("--timeout", type=float, default=30)
    return parser


def main(argv=None):
    parser = _parser()
    args = parser.parse_args(argv)
    if not 1 <= args.top_k <= 13 or (args.limit is not None and args.limit < 1):
        parser.error("top-k must be 1–13 and limit must be positive.")
    if args.max_requests < 0 or any(not isfinite(n) or n <= 0 for n in (args.max_seconds, args.timeout)):
        parser.error("Invalid request or execution budget.")
    if args.split == "test" and (not args.confirm_test or args.top_k != 3 or args.query_mode != QUERY_DEFAULT or args.oracle):
        parser.error("Held-out runs require --confirm-test, top-k 3, the production query mode, and no oracle.")
    if args.oracle and not args.alignment:
        parser.error("The reference-informed oracle requires checked element alignment.")
    if (args.execute and args.output is None) or (args.resume and not args.execute):
        parser.error("--execute requires --output, and --resume requires --execute.")
    try:
        config, examples, alignment = _plan(args)
        recovery = recovery_source(args.recover_from, args.output, config, examples) if args.recover_from else None
        if args.dry_run or not examples:
            print(json.dumps({"dry_run": args.dry_run, "selected": len(examples), "configuration": config, "recovery": recovery[-1] if recovery else None,
                              "empty_selection": "No eligible examples." if not examples else None}, indent=2))
            return 0
        result = _execute(args, config, examples, alignment, recovery=recovery)
    except (OSError, ValueError) as error:
        # Errors carry no model response, request data, or credentials in ordinary runs.
        parser.exit(2, f"benchmark: {_sanitize(str(error))}\n")
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
