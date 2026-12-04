"""Read-only selection and compatibility checks for failed-only recovery."""

from collections import defaultdict
import hashlib
import json

from evaluation.benchmark_services import ExperimentMismatch

# Exact historical hashes from the dev-text-v1 implementation, before the
# retry/telemetry and evidence-metric changes. Other source changes are refused.
_PRE_RELIABILITY = {
    "main.py": "974923cdf697a2bcac01a6f8d1de58a6de9e96124af3b242b06a2bc018debd0b",
    "detection/detector.py": "db79d9e6309da308acb63bf9c3f1aeb1cfbb0bf872a7c5d3b67e9ffa6bcaf7ed",
    "detection/image_detector.py": "fe6f7a698daffb8af1f0d8ad133efbf05191fa48f514a270be22e9f05e771444",
    "classification/classifier.py": "153f54a56d1ff467de27cf1012c77f9a6bb5272b8b2d46e116c433a9a60ce31f",
    "reports/deduplication.py": "48ff8b9436707aaf58fe7f615f153a954f0e81a4d6df725e8d652baa26d72bc8",
    "validation/validator.py": "d90eb21ce47c982b1ab1d7d67cf2f965de62117acb2db9412cb262b4d692a9d0",
    "evaluation/benchmark.py": "f958b49095d4a0a5710f9ce147b0e5f0c8a40f46ac97947b89970a6ecdfb1b49",
    "evaluation/benchmark_pipeline.py": "7c737d7411acd5d740875396fdeba33b97e0e5a66982e5fc6b9cb5c0e800e2a6",
    "evaluation/benchmark_services.py": "53f67a539c2b8ec283e0ff54371cd7ac45b762c596b4d1e96c81581f876d53bd",
    "evaluation/metrics.py": "113adee73810dcebe774051e20cb41c408d239dc7c393d4f3a6fc1baeea59617",
}
# Known v1 successor code. Any later edit requires a new compatibility review.
_V1_SUCCESSOR = {
    "main.py": "6ca64959319ed9d976ddb9ed88dba40427521bdbeec70dae229b249de679bb33",
    "detection/detector.py": "d6b9e3b5a467c5b391a907a3a4010f2feee8dc12d26e4afed333be0b5e7aba0a",
    "detection/image_detector.py": "080f45029228a2347cda390b005293abee34d6011fe393f483b6e05207fb0c0f",
    "classification/classifier.py": "7db4d67168d63daff37cbdd92567378d1c82634c4cea9729fa38e47f00b504e7",
    "reports/deduplication.py": "f6dea88d1f80b88fa1562a12c31f0ddbbcc05a29c2df2ddff68e8ca13845f734",
    "validation/validator.py": "ccfa2e91e92c86b4740eae66ea6e58410a1e45cc415c8de8dfe18e9a64baa7f7",
    "evaluation/benchmark.py": "ed5fd4b07b993fcb80639e5c14e0fce3fda00b51f4a25b3da7ff9cfb0cc7e631",
    "evaluation/benchmark_pipeline.py": "cb983ac46b0b383688a027d3960ef0fe4ddbdb5a1f897517b3b609890e44a0ff",
    "evaluation/benchmark_services.py": "184e36253a6d86d14b84c154ee19a29f003fc31871c53af52ee593742ce81959",
    "evaluation/metrics.py": "b34baeaf1242d912701d8cd1564948c4f83ba69bfe338c9127b6e09a102e561c",
    "model_reliability.py": "d3b3051c16d9248e7c923e013aa8cfa0bf0da73f152b7a0d06796ea190a65357",
}

_NEW_FILES = {"model_reliability.py", "evaluation/recovery.py"}


def _compatibility(original, requested):
    if original == requested:
        return "exact"
    old, new = original["code_sha256"], requested["code_sha256"]
    legacy = {k: _PRE_RELIABILITY.get(k, v) for k, v in new.items() if k not in _NEW_FILES}
    if (old == legacy and all(new.get(k) == v for k, v in _V1_SUCCESSOR.items())
            and original.get("retry_policy") is None
            and {k: v for k, v in original.items() if k != "code_sha256"}
            == {k: v for k, v in requested.items() if k not in {"code_sha256", "retry_policy"}}):
        return "pre_reliability_to_v1"
    raise ExperimentMismatch("Recovery source is incompatible with this experiment configuration.")


def recovery_source(source, destination, configuration, examples):
    if destination is not None:
        source, output = source.resolve(), destination.resolve()
        if source.is_relative_to(output) or output.is_relative_to(source):
            raise ValueError("Recovery output must be separate from the source run.")
    selected = {e.example_id for e in examples}
    approaches = configuration["approaches"]
    if configuration["oracle"]:
        raise ValueError("Failed-only recovery supports ordinary benchmark approaches only.")
    digest = hashlib.sha256()

    def read(name, *, optional=False):
        path = source / name
        if optional and not path.exists():
            return None
        data = path.read_bytes()
        digest.update(name.encode() + b"\0" + hashlib.sha256(data).digest())
        return json.loads(data)

    manifest = read("run.json")
    compatibility = _compatibility(manifest["configuration"], configuration)
    if manifest.get("recovery"):
        raise ValueError("Recover from an original benchmark run, or resume the existing recovery.")
    index = read("index.json", optional=True)
    audits, detections = {}, {}
    attempts = []
    for key in sorted(selected):
        if configuration["detection_mode"] == "shared":
            detection = read(f"detection-{key}.json", optional=True)
            if detection is not None:
                detections[key] = detection
                attempts.extend(detection["telemetry"]["attempts"])
        for approach in approaches:
            audit = read(f"{key}-{approach}.json", optional=True)
            if audit is None:
                continue
            if (audit["example_id"], audit["approach"]) != (key, approach):
                raise ExperimentMismatch("Recovery source checkpoint identity mismatch.")
            if configuration["detection_mode"] == "shared" and audit.get("detection") != detections.get(key):
                raise ExperimentMismatch("Source checkpoint does not match its shared detection.")
            audits[key, approach] = audit
            attempts.extend(audit["telemetry"]["attempts"])

    configured = {stage: details["model"].removeprefix("models/")
                  for stage, details in configuration["models"].items()}
    reported = defaultdict(set)
    for row in attempts:
        if row["kind"] != "chat":
            continue
        stage = row["stage"]
        if row["model"].removeprefix("models/") != configured.get(stage):
            raise ExperimentMismatch("A source checkpoint has a different requested model.")
        if row.get("reported_model"):
            reported[stage].add(row["reported_model"].removeprefix("models/"))
        elif row["outcome"] == "parsed":
            raise ExperimentMismatch("A successful source request has no reported model to verify.")
    if any(len(identifiers) != 1 for identifiers in reported.values()):
        raise ExperimentMismatch("Source reported mixed models within a stage.")
    expected = {stage: next(iter(reported[stage])) if reported[stage] else model
                for stage, model in configured.items()}
    failed = {key for key, audit in audits.items() if (audit.get("final") or {}).get("failure")}
    return audits, detections, failed, index, {
        "source_run_id": manifest["run_id"], "source_directory": str(source.resolve()),
        "source_checkpoint_sha256": digest.hexdigest(), "compatibility": compatibility,
        "expected_reported_models": expected, "failed_checkpoints": len(failed),
    }
