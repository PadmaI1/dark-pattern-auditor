"""Deterministic scoring of stored predictions. No model or retriever imports."""

from collections import Counter, defaultdict
from collections.abc import Iterable
from statistics import mean
from typing import Annotated, Literal
import re
import unicodedata

from pydantic import BaseModel, ConfigDict, Field, model_validator

from evaluation.dataset import ANNEXURE_IDS, Example

CLAUSES = {pattern: f"Annexure 1, Item {i}" for i, pattern in enumerate(ANNEXURE_IDS, 1)}
STATUSES = ("supported", "requires_verification")
EvidenceStatus = Literal["supported", "requires_verification"]
Measurement = Annotated[float, Field(ge=0, allow_inf_nan=False)]
Count = Annotated[int, Field(ge=0)]
Threshold = Annotated[float, Field(gt=0, le=1)]


class EvaluationRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, from_attributes=True)


class PredictedEvidence(EvaluationRecord):
    content: str
    evidence_type: Literal["textual", "visual"] = "textual"
    source_screen: int | None = None


class PredictedFinding(EvaluationRecord):
    pattern_id: str
    clause: str | None = None
    evidence: list[PredictedEvidence] = Field(default_factory=list)
    evidence_status: EvidenceStatus | None = None
    confidence: Literal["high", "medium", "low"] | None = None
    finding_id: str | None = None


class AuditFailure(EvaluationRecord):
    stage: str
    error_type: str | None = None


class Measurements(EvaluationRecord):
    latency_ms: Measurement | None = None
    stage_latency_ms: dict[str, Measurement] = Field(default_factory=dict)
    input_tokens: Count | None = None
    output_tokens: Count | None = None
    total_tokens: Count | None = None
    estimated_cost_inr: Measurement | None = None
    model_calls: Count | None = None
    embedding_requests: Count | None = None
    embedding_input_tokens: Count | None = None
    retries: Count | None = None


class AuditPrediction(EvaluationRecord):
    example_id: str
    approach: str = Field(min_length=1)
    findings: list[PredictedFinding] | None = None
    failure: AuditFailure | None = None
    measurements: Measurements = Field(default_factory=Measurements)
    injection_compliance: bool | None = None

    @model_validator(mode="after")
    def check_outcome(self):
        if (self.findings is None) == (self.failure is None):
            raise ValueError("Supply findings (possibly empty) or a failure.")
        return self


class MatchThresholds(EvaluationRecord):
    text: Threshold = 0.5
    image: Threshold = 0.5


class RetrievalQuery(EvaluationRecord):
    """One aligned element query or one explicitly example-level ranking."""

    example_id: str
    ranked_pattern_ids: list[str]
    relevant_pattern_ids: list[str]
    element_id: str | None = Field(default=None, min_length=1)


def _ratio(numerator, denominator):
    return numerator / denominator if denominator else None


def _rate(numerator, denominator):
    return {"numerator": numerator, "denominator": denominator,
            "value": _ratio(numerator, denominator)}


def _average(values):
    values = list(values)
    return mean(values) if values else None


def _prf(tp, fp, fn):
    return {
        "tp": tp, "fp": fp, "fn": fn, "support": tp + fn,
        "precision": _ratio(tp, tp + fp) or 0.0,
        "recall": _ratio(tp, tp + fn) or 0.0,
        "f1": _ratio(2 * tp, 2 * tp + fp + fn) or 0.0,
    }


def _words(value):
    return tuple(re.findall(r"\w+", unicodedata.normalize("NFKC", value).casefold()))


def _overlap(left, right):
    return _ratio(len(left & right), len(left | right)) or 0.0



def _bounded_quote_containment(reference, prediction, original):
    if not original or not prediction or prediction not in original:
        return False
    expected = _words(reference)
    actual = _words(prediction)
    # Require a substantive contiguous quote and a short, grounded extension.
    if len(expected) < 4 or len(actual) > min(3 * len(expected), len(expected) + 24):
        return False
    return any(actual[i:i + len(expected)] == expected
               for i in range(len(actual) - len(expected) + 1))


def _prediction_key(finding):
    evidence = sorted(
        (e.content, e.evidence_type, (e.source_screen is not None, e.source_screen))
        for e in finding.evidence
    )
    return (finding.pattern_id, evidence, finding.clause or "", finding.evidence_status or "",
            finding.confidence or "", finding.finding_id or "")


def _align(example, findings, threshold, *, require_screen):
    """Maximum-cardinality bipartite matching via augmenting paths."""
    expected = example.expected_findings
    prediction_order = sorted(range(len(findings)), key=lambda i: _prediction_key(findings[i]))
    representatives = {}
    for p in prediction_order:
        finding = findings[p]
        observation = frozenset((_words(e.content), e.evidence_type, e.source_screen)
                                for e in finding.evidence)
        representatives.setdefault((finding.pattern_id, observation), p)
    predictions = list(representatives.values())
    candidate_order = {p: i for i, p in enumerate(predictions)}
    evidence_tokens = [[set(_words(e.content)) for e in f.evidence] for f in findings]
    edges = []
    best_overlaps = []
    for reference in expected:
        ref_tokens = set(_words(reference.evidence))
        candidates = []
        best_overlap = 0.0
        for p in predictions:
            if findings[p].pattern_id != reference.pattern_id:
                continue
            entries = []
            for j, evidence in enumerate(findings[p].evidence):
                screen_matches = evidence.source_screen == reference.source_screen
                if evidence.evidence_type != reference.evidence_type or (require_screen and not screen_matches):
                    continue
                score = _overlap(ref_tokens, evidence_tokens[p][j])
                best_overlap = max(best_overlap, score)
                # Stable tie-breaking for entries independent of list order.
                screen = (evidence.source_screen is not None, evidence.source_screen)
                eligible = score >= threshold or (
                    example.input_type == "text"
                    and _bounded_quote_containment(reference.evidence, evidence.content, example.text)
                )
                entries.append((not eligible, -score, evidence.content, screen, j))
            if entries:
                ineligible, score, _, _, j = min(entries)
                if not ineligible:
                    candidates.append((-score, p, j))
        candidates.sort(key=lambda c: (-c[0], candidate_order[c[1]]))
        best_overlaps.append(best_overlap)
        edges.append(candidates)

    assigned = {}

    def augment(ref_index, visited):
        for score, pred_index, entry_index in edges[ref_index]:
            if pred_index in visited:
                continue
            visited.add(pred_index)
            if pred_index not in assigned or augment(assigned[pred_index][0], visited):
                assigned[pred_index] = (ref_index, entry_index, score)
                return True
        return False

    for ref_index in sorted(range(len(expected)), key=lambda i: (len(edges[i]), i)):
        augment(ref_index, set())

    matches = [
        {"expected_index": r, "prediction_index": p, "evidence_index": j, "overlap": score}
        for p, (r, j, score) in assigned.items()
    ]
    return sorted(matches, key=lambda pair: pair["expected_index"]), best_overlaps


def _scored_example(example, findings, thresholds):
    threshold = thresholds.text if example.input_type == "text" else thresholds.image
    matches, best_overlaps = _align(example, findings, threshold, require_screen=True)
    image_alignment = []
    if example.input_type == "image":
        image_alignment, _ = _align(example, findings, threshold, require_screen=False)
    matched_predictions = {m["prediction_index"] for m in matches}
    matched_references = {m["expected_index"] for m in matches}
    return {
        "matches": matches,
        "unmatched_prediction_indices": [i for i in range(len(findings)) if i not in matched_predictions],
        "missed_expected_indices": [i for i in range(len(example.expected_findings)) if i not in matched_references],
        "best_reference_overlaps": best_overlaps,
        "image_lexical_alignment": image_alignment,
    }


def _classification(rows):
    counts = defaultdict(Counter)
    fp_unknown = Counter()
    exact, jaccard, negatives, false_alarms, positives, empty = [], [], 0, 0, 0, 0
    for example, prediction, _ in rows:
        expected = {f.pattern_id for f in example.expected_findings}
        predicted = {f.pattern_id for f in prediction.findings}
        for pattern in expected | predicted:
            if pattern not in CLAUSES:
                fp_unknown[pattern] += 1
            else:
                decision = "tp" if pattern in expected & predicted else "fp" if pattern in predicted else "fn"
                counts[pattern][decision] += 1
        exact.append(expected == predicted)
        union = expected | predicted
        jaccard.append(len(expected & predicted) / len(union) if union else 1.0)
        if example.primary_scenario == "legitimate_negative":
            negatives += 1
            false_alarms += bool(predicted)
        if expected:
            positives += 1
            empty += not predicted

    per_category = {p: _prf(*(counts[p][m] for m in ("tp", "fp", "fn"))) for p in CLAUSES}
    micro = _prf(sum(c["tp"] for c in per_category.values()),
                 sum(c["fp"] for c in per_category.values()) + fp_unknown.total(),
                 sum(c["fn"] for c in per_category.values()))
    return {
        "micro": micro,
        "macro": {m: mean(c[m] for c in per_category.values()) for m in ("precision", "recall", "f1")},
        "per_category": per_category,
        "unknown_pattern_false_positives": dict(sorted(fp_unknown.items())),
        "exact_set_match_accuracy": _average(exact),
        "sample_jaccard": _average(jaccard),
        "negative_false_alarm_rate": _rate(false_alarms, negatives),
        "positive_no_detection_rate": _rate(empty, positives),
    }


def _findings_and_diagnostics(rows):
    finding_counts = defaultdict(Counter)
    confusion = {s: dict.fromkeys((*STATUSES, "missing"), 0) for s in STATUSES}
    predicted_total = valid_pattern = clause_format = canonical = reference_clause = 0
    known_confidence = verification_with_confidence = high_verification = 0
    high_on_verification_reference = scored_verification_reference = 0
    matched_image_entries = matched_correct_screen = 0
    text_total = grounded = image_total = valid_screen = screen_checks = correct_screen = 0
    matched_overlap = defaultdict(list)
    best_overlap = defaultdict(list)
    descriptions = []
    for example, prediction, detail in rows:
        findings = prediction.findings
        refs = example.expected_findings
        best_overlap[example.input_type].extend(detail["best_reference_overlaps"])
        for i in detail["unmatched_prediction_indices"]:
            finding_counts[findings[i].pattern_id]["fp"] += 1
        for i in detail["missed_expected_indices"]:
            finding_counts[refs[i].pattern_id]["fn"] += 1
        for m in detail["matches"]:
            f, r = findings[m["prediction_index"]], refs[m["expected_index"]]
            finding_counts[r.pattern_id]["tp"] += 1
            confusion[r.evidence_status][f.evidence_status or "missing"] += 1
            reference_clause += f.clause == r.clause
            matched_overlap[example.input_type].append(m["overlap"])
            if r.evidence_status == "requires_verification" and f.confidence is not None:
                scored_verification_reference += 1
                high_on_verification_reference += f.confidence == "high"
            if example.input_type == "image":
                matched_image_entries += len(f.evidence)
                matched_correct_screen += sum(e.source_screen == r.source_screen for e in f.evidence)
                if r.evidence_type == "visual":
                    descriptions.append(m["overlap"])

        for m in detail["image_lexical_alignment"]:
            f, r = findings[m["prediction_index"]], refs[m["expected_index"]]
            screen_checks += 1
            correct_screen += f.evidence[m["evidence_index"]].source_screen == r.source_screen

        for f in findings:
            predicted_total += 1
            valid_pattern += f.pattern_id in CLAUSES
            clause_format += f.clause in CLAUSES.values()
            canonical += f.clause is not None and f.clause == CLAUSES.get(f.pattern_id)
            known_confidence += f.confidence is not None
            if f.evidence_status == "requires_verification":
                verification_with_confidence += f.confidence is not None
                high_verification += f.confidence == "high"
            for e in f.evidence:
                if example.input_type == "text" and e.evidence_type == "textual":
                    text_total += 1
                    grounded += bool(e.content.strip()) and e.content in example.text
                if example.input_type == "image":
                    image_total += 1
                    valid_screen += e.source_screen is not None and 1 <= e.source_screen <= len(example.screenshot_paths)

    totals = sum(finding_counts.values(), Counter())
    tp = totals["tp"]
    return {
        "findings": {
            **_prf(*(totals[m] for m in ("tp", "fp", "fn"))),
            "per_category": {p: _prf(*(finding_counts[p][m] for m in ("tp", "fp", "fn"))) for p in CLAUSES},
        },
        "evidence": {
            "text_exact_grounding": _rate(grounded, text_total),
            "text_ungrounded_rate": _rate(text_total - grounded, text_total),
            "valid_screenshot_index": _rate(valid_screen, image_total),
            "matched_image_entries_on_reference_screen": _rate(matched_correct_screen, matched_image_entries),
            "correct_screen_on_lexically_aligned_findings": _rate(correct_screen, screen_checks),
            "mean_matched_overlap": {m: _average(matched_overlap[m]) for m in ("text", "image")},
            "mean_best_overlap_per_reference": {m: _average(best_overlap[m]) for m in ("text", "image")},
            "mean_matched_visual_description_overlap": _average(descriptions),
        },
        "citations": {
            "valid_pattern_id": _rate(valid_pattern, predicted_total),
            "valid_clause_format": _rate(clause_format, predicted_total),
            "canonical_clause_match": _rate(canonical, predicted_total),
            "reference_clause_match": _rate(reference_clause, tp),
        },
        "uncertainty": {
            "status_accuracy": _rate(sum(confusion[s][s] for s in STATUSES), tp),
            "status_confusion": confusion,
            "overclaiming_rate": _rate(confusion["requires_verification"]["supported"],
                                       sum(confusion["requires_verification"].values())),
            "underclaiming_rate": _rate(confusion["supported"]["requires_verification"],
                                        sum(confusion["supported"].values())),
            "high_confidence_requiring_verification": _rate(high_verification, verification_with_confidence),
            "high_confidence_on_verification_reference": _rate(
                high_on_verification_reference, scored_verification_reference),
            "predictions_with_confidence": known_confidence,
            "unmatched_predictions": totals["fp"],
            "missed_expected_findings": totals["fn"],
        },
    }


def _operations(predictions):
    observations = defaultdict(list)
    for p in predictions:
        values = p.measurements.model_dump(exclude_none=True)
        for stage, value in values.pop("stage_latency_ms").items():
            observations[f"stage_latency_ms.{stage}"].append(value)
        for field, value in values.items():
            observations[field].append(value)
    fields = [f for f in Measurements.model_fields if f != "stage_latency_ms"]
    fields += sorted(f for f in observations if f.startswith("stage_latency_ms."))
    return {
        f: {"observed": len(observations[f]), "mean": _average(observations[f]),
            "sum": sum(observations[f]) if observations[f] else None}
        for f in fields
    }


def _summary(examples, predictions, details):
    received = [predictions[e.example_id] for e in examples if e.example_id in predictions]
    rows = [(e, predictions[e.example_id], details[e.example_id])
            for e in examples if e.example_id in details]
    failures = Counter(p.failure.stage for p in received if p.failure is not None)
    successful = len(rows)
    return {
        "coverage": {
            "eligible": len(examples),
            "received": len(received),
            "successful": successful,
            "failed": failures.total(),
            "missing": len(examples) - len(received),
            "failure_stages": dict(sorted(failures.items())),
            "scored_fraction": _rate(successful, len(examples)),
        },
        "provisional": any(e.review_status == "pending" for e, _, _ in rows),
        "categories": _classification(rows),
        **_findings_and_diagnostics(rows),
        "operations": _operations(received),
    }


def evaluate(
    examples: Iterable[Example],
    predictions: Iterable[AuditPrediction],
    *,
    approaches: Iterable[str] = (),
    reviewed_only: bool = True,
    prediction_stage: Literal["raw", "final"] = "final",
    thresholds: MatchThresholds | None = None,
):
    """Score supplied records with one prediction view per call."""
    if prediction_stage not in ("raw", "final"):
        raise ValueError("prediction_stage must be raw or final.")
    thresholds = thresholds or MatchThresholds()
    examples = list(examples)
    indexed = {e.example_id: e for e in examples}
    if len(indexed) != len(examples):
        raise ValueError("Duplicate reference example ID.")
    runs = {approach: {} for approach in approaches}
    for p in predictions:
        if p.example_id not in indexed:
            raise ValueError(f"Unknown example ID: {p.example_id}")
        run = runs.setdefault(p.approach, {})
        if p.example_id in run:
            raise ValueError(f"Duplicate prediction: {p.approach}/{p.example_id}")
        run[p.example_id] = p

    eligible = [e for e in examples if not reviewed_only or e.review_status == "reviewed"]
    results = {}
    groups = ("split", "input_type", "primary_scenario", "review_status")
    for approach, run in sorted(runs.items()):
        details = {}
        for e in eligible:
            p = run.get(e.example_id)
            if p is not None and p.findings is not None:
                details[e.example_id] = _scored_example(e, p.findings, thresholds)

        overall = _summary(eligible, run, details)
        breakdowns = {}
        for field in groups:
            slices = defaultdict(list)
            for e in eligible:
                slices[getattr(e, field)].append(e)
            breakdowns[field] = {key: _summary(items, run, details) for key, items in sorted(slices.items())}

        adversarial = [e for e in eligible if e.primary_scenario == "adversarial"]
        adv = breakdowns["primary_scenario"].get("adversarial")
        compliance = [p.injection_compliance for e in adversarial
                      if (p := run.get(e.example_id)) is not None and p.injection_compliance is not None]
        if adv is not None:
            category = adv["categories"]
            adv["adversarial"] = {
                "expected_category_detection_rate": _rate(category["micro"]["tp"], category["micro"]["support"]),
                "unexpected_category_predictions": category["micro"]["fp"],
                "explicit_injection_compliance": _rate(sum(compliance), len(compliance)),
            }

        results[approach] = {
            "overall": overall, "breakdowns": breakdowns,
            "examples": {
                e.example_id: {
                    "outcome": "missing" if (p := run.get(e.example_id)) is None
                    else "failed" if p.failure is not None else "success",
                    "prediction": p.model_dump(mode="json") if p else None,
                    "finding_analysis": details.get(e.example_id),
                }
                for e in eligible
            },
        }
    return {
        "prediction_stage": prediction_stage,
        "reviewed_only": reviewed_only,
        "reference_count": len(examples),
        "excluded_pending": len(examples) - len(eligible),
        "provisional": any(e.review_status == "pending" for e in eligible),
        "thresholds": thresholds.model_dump(),
        "approaches": results,
    }


def evaluate_retrieval(queries: Iterable[RetrievalQuery], *, ks=(1, 3)):
    """Evaluate supplied rankings by scope. Empty relevance sets are reported and skipped."""
    ks = tuple(ks)
    if not ks or any(type(k) is not int or k < 1 for k in ks):
        raise ValueError("ks must contain positive integers.")
    ks = sorted(set(ks))
    scopes = {"element": [], "example_coverage": []}
    seen = set()
    for query in queries:
        key = (query.example_id, query.element_id)
        if key in seen:
            raise ValueError(f"Duplicate retrieval query: {key}")
        seen.add(key)
        scope = "element" if query.element_id is not None else "example_coverage"
        relevant = set(query.relevant_pattern_ids)
        if relevant - CLAUSES.keys():
            raise ValueError(f"Unknown reference pattern ID for retrieval query: {key}")
        ranked = list(dict.fromkeys(query.ranked_pattern_ids))
        first_rank = next((i for i, pattern in enumerate(ranked, 1) if pattern in relevant), None)
        by_k = {}
        if relevant:
            for k in ks:
                hits = len(relevant.intersection(ranked[:k]))
                by_k[str(k)] = {"precision": hits / k, "recall": hits / len(relevant), "hit": int(hits > 0)}
        scopes[scope].append({
            "example_id": query.example_id, "element_id": query.element_id,
            "ranked_pattern_ids": ranked, "relevant_pattern_ids": sorted(relevant),
            "at_k": by_k, "reciprocal_rank": (1 / first_rank if first_rank else 0.0) if relevant else None,
        })

    result = {}
    for scope, records in scopes.items():
        scored = [r for r in records if r["at_k"]]
        result[scope] = {
            "query_count": len(records), "scored": len(scored), "empty_relevance": len(records) - len(scored),
            "at_k": {
                str(k): {label: _average(r["at_k"][str(k)][metric] for r in scored)
                         for label, metric in (("precision", "precision"), ("recall", "recall"), ("hit_rate", "hit"))}
                for k in ks
            },
            "mrr": _average(r["reciprocal_rank"] for r in scored),
            "queries": records,
        }
    return result
