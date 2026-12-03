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


