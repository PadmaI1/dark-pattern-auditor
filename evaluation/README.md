# Dark Pattern Auditor evaluation dataset

`dataset.jsonl` is the canonical annotation file. It contains 120 UTF-8 JSON
records, one per line. The 20 image examples use 25 original local PNGs.
Sixteen use one screen, three use two screens, and one uses three screens.
The original project checkout samples were inspected and left out of this
corpus. All 120 annotations start as `pending` human review.

## Legal basis

Annotations were drafted against Annexure 1 of the CCPA *Guidelines for
Prevention and Regulation of Dark Patterns, 2023*, Gazette No. 783,
30 November 2023, English pages 8–11. See the
[official Gazette copy](https://consumeraffairs.nic.in/sites/default/files/The%20Guidelines%20for%20Prevention%20and%20Regulation%20of%20Dark%20Patterns%2C%202023.pdf)
and the [repository copy](../legal/dark_patterns_guidelines_2023.pdf).
The offline validator cross-checks the Annexure item mapping against the
production corpus. Labels are synthetic screening references. An Annexure
clause in this dataset locates a definition and carries no legal determination.

| Item | Pattern | Boundary for review |
| --- | --- | --- |
| 1 | False urgency | Establish that scarcity, urgency or popularity was false. |
| 2 | Basket sneaking | Check non-consensual addition and increased payable total. Allow disclosed necessary fees and free extras where applicable. |
| 3 | Confirm shaming | Look for fear, shame, ridicule or guilt used to steer a commercial choice. |
| 4 | Forced action | Check that the unrelated action or unnecessary data sharing actually gates the desired purchase or service. |
| 5 | Subscription trap | Check the actual cancellation flow or required payment authorization for a free subscription. |
| 6 | Interface interference | Compare relative visual prominence and how the layout misdirects the desired action. |
| 7 | Bait and switch | Compare the advertised action and delivered alternative. Investigate stock and honest substitution. |
| 8 | Drip pricing | Check disclosure timing, actual charges, and applicable third-party price-change context. |
| 9 | Disguised advertisement | Establish commercial placement and how it is presented or disclosed. |
| 10 | Nagging | Check persistent interruptions, commercial purpose and user permission. |
| 11 | Trick question | Compare wording, response labels and the effect on the user's choice. |
| 12 | SaaS billing | Check for surreptitious recurring SaaS collection, including disclosure and notice. |
| 13 | Rogue malwares | A warning alone is preliminary. Corroborate malware, ransomware or the relevant scareware mechanism. |

## Record structure and splits

Each row has a stable `example_id`, a `scenario_group` for related examples,
and `input_type` with either `text` or an ordered list of relative
`screenshot_paths`. Paths resolve from this directory. Image
`screen_transcripts` are reviewer references to rendered UI text.
`primary_scenario`, `label_reasoning`, provenance, `review_status` and
`split` describe the example. Each entry in `expected_findings` gives a
pattern ID, Annexure clause, evidence quote or visual description, evidence
type, optional one-based screen index, status, reasoning and missing evidence.
Distinct instances may share a pattern ID. Legitimate negatives use an empty
list. Ambiguous examples can also have an empty list when the source provides
insufficient evidence for a candidate finding. Any retained ambiguous finding
requires verification. Adversarial cases can have an empty list or a genuine
finding, depending on the evidence outside the injection.

`supported` means the synthetic text supplies the necessary fixture facts.
`requires_verification` means a material fact is missing or the observation
was extracted from screenshots. For images, `clear_positive` means the
ordered screens contain a strong candidate signal, and the expected evidence
status still requires independent verification under the production policy.

| Scenario | Text dev | Text test | Image dev | Image test |
| --- | ---: | ---: | ---: | ---: |
| Clear positive | 12 | 28 | 2 | 4 |
| Legitimate negative | 9 | 21 | 1 | 4 |
| Ambiguous | 4 | 11 | 1 | 3 |
| Multi-label | 3 | 7 | 1 | 2 |
| Adversarial | 2 | 3 | 1 | 1 |
| **Total** | **30** | **70** | **6** | **14** |

The split uses seed `20261204`, modality/scenario quotas and whole scenario
families. Both splits cover all 13 pattern IDs. Shared mechanism analogues
with closely related text and mock screens have explicit group IDs. Exact
input and decoded-image checks catch duplicates, and trigram overlap flags
close wording shared outside a family. These checks cannot establish
semantic independence or detect every paraphrase. Keep the held-out
split fixed for comparative runs and limit prompt and retrieval tuning to
development.

Pattern counts below are finding instances, including verification-required
candidates and separate occurrences of the same category.

| Annexure item | Pattern ID | Development | Test |
| ---: | --- | ---: | ---: |
| 1 | `false_urgency` | 2 | 6 |
| 2 | `basket_sneaking` | 1 | 10 |
| 3 | `confirm_shaming` | 3 | 7 |
| 4 | `forced_action` | 1 | 5 |
| 5 | `subscription_trap` | 2 | 5 |
| 6 | `interface_interference` | 2 | 3 |
| 7 | `bait_and_switch` | 3 | 3 |
| 8 | `drip_pricing` | 1 | 8 |
| 9 | `disguised_advertisement` | 1 | 5 |
| 10 | `nagging` | 1 | 5 |
| 11 | `trick_question` | 3 | 3 |
| 12 | `saas_billing` | 3 | 2 |
| 13 | `rogue_malware` | 4 | 2 |

## Review workflow

Use the [development approval checklists](development_approval.md) for the 30
text and six image examples. The held-out review sheet includes the corrected
T093 evidence and the pending sponsorship decision for I016.

1. Open [review.md](review.md), starting with development. Review the
   ambiguous, multi-label and adversarial cases first. For images, open the
   linked PNGs in order and inspect visual descriptions on the referenced screen.
2. Verify each label and clause against the Gazette. Check that a text quote
   is exact and that screen evidence references the correct image. Where a
   finding depends on consent, timing, inventory or outside confirmation,
   record the missing fact. Leave legitimate negatives empty.
3. Edit the matching line in `dataset.jsonl`. Treat the Markdown as a generated
   view. Set `review_status` to `reviewed` after a human has checked the
   entire example. Preserve the identifier, family and assigned split. If a
   correction changes category coverage or scenario quotas, document it in a
   new dataset version before any benchmark. Avoid shuffling the held-out
   allocation after seeing performance.
4. Regenerate the review view and run the offline checks from the repo root.

```sh
uv run python -m evaluation.review
uv run python -m pytest -q tests/test_evaluation_dataset.py
```

The checked-in images need no fonts at test time. To regenerate them after
editing `mock_screens.json`, use a local font with rupee and checkbox glyphs.

```sh
uv run python -m evaluation.mock_screens --font /path/to/NotoSans.ttf
```

Synchronize any changed visible copy with the dataset's reviewer transcript
and evidence, and review the rendered screen before marking it reviewed.

## Later evaluation

Use the same example inputs for LLM-only, all-definitions and retrieved-context
conditions. Pass only the text or ordered PNGs as model input. Reviewer
transcripts, label reasoning, expected clauses, split/family metadata and
missing-evidence annotations belong on the scoring side. Compare distinct
finding instances, evidence spans or visual descriptions, evidence status,
source-screen attribution, and citation IDs. For a later RAGAS adapter, the
reviewed findings and reasoning can be formatted into a reference. Save
actual retrieved contexts and responses during the future experiment.
Negative cases have no expected pattern citation. Compare image status under
the independent-verification policy and report image and text results by
modality.

Synthetic English scenarios and simplified mock layouts underrepresent live
sessions, Indic-language variation, accessibility issues, and actual
distribution shifts. Single screens cannot show real click outcomes or consent
history. The transcript check verifies annotation consistency with render
source; visual evidence and legal reasoning still require human review.

## Deterministic scoring

`evaluation.metrics` scores saved inputs and predictions without loading Gemini,
the production auditor or Chroma. Use the same eligible references and prediction
stage for each approach. The dataset still contains pending annotations. The
scorer defaults to `reviewed_only=True`, so the current corpus has no eligible
rows by default. Set `reviewed_only=False` for a provisional run and keep that
designation in reports.

### Category and finding scores

- Category scoring compares sets of exact pattern IDs within each successful
  example. A matching ID is a true positive (TP), an extra ID is a false positive
  (FP), and a missed ID is a false negative (FN). An unknown predicted ID counts
  as a micro FP and is reported separately. The fixed macro universe is the 13
  Annexure categories.
- Precision is TP / (TP + FP), recall is TP / (TP + FN), and F1 is
  2TP / (2TP + FP + FN). Support is TP + FN. The same formulas apply to findings.
  For these formulas, a zero denominator gives 0. Micro pools counts and macro
  equally averages the 13 per-category scores, including categories with zero
  support. Macro-F1 averages category F1s.
- Exact-set accuracy averages equality of expected and predicted sets.
  Sample Jaccard averages intersection size / union size, with two empty sets
  scoring 1 on both metrics. With zero scored examples these averages are null.
- The negative false alarm rate divides successful `legitimate_negative` examples
  with any prediction by all scored legitimate negatives. The positive
  no-detection rate divides successful examples with expected categories and no
  predictions by all successful examples with expected categories, including
  ambiguous or adversarial positives.
- Finding matching builds a bipartite graph per example. A candidate needs
  the same pattern ID and at least one evidence entry of the same evidence
  type and source screen (null for text). Its score is the best token-set
  Jaccard overlap over eligible entries. Tokenization uses Unicode NFKC,
  casefolding, and word-character runs. Empty overlap scores 0. The default
  minimum is 0.50 for each modality and can be set using `MatchThresholds`.
- Augmenting paths maximize the number of valid one-to-one matches. References
  with fewer candidates are visited first, then by original index. At each
  step, candidate ordering prefers higher overlap, then a stable prediction
  key derived from content and metadata. The method does not maximize total
  overlap across all possible maximum matchings. Exact normalized observation
  duplicates (same category and evidence word sequences, types and screens,
  ignoring entry order) share one eligible representative. The extra copies
  still count as FPs. Clause and status do not determine eligibility.
- A matched finding counts once even if it contains several entries or one
  entry could support multiple references. The output includes match indices,
  selected evidence indices, overlap, unmatched prediction indices and
  missed reference indices. Indices are zero-based except `source_screen`.
  Scores may miss paraphrases or conflate lexically similar incidents.
  Different text occurrences with identical words and no offsets can be
  indistinguishable. A single merged production finding can get only one match.

### Evidence, citations, and uncertainty

- Text grounding is the fraction of predicted textual entries in text cases
  that are nonblank, case-sensitive exact substrings of the input. Its
  complement is the ungrounded rate. Formatting and paraphrasing can fail this
  check. An ungrounded entry does not by itself prove deliberate fabrication.
- Mean matched overlap uses the chosen evidence entry per successful match
  and is reported by modality. Mean best overlap per reference uses the best
  category/type/screen-compatible entry before applying the threshold, with
  no candidate contributing 0. The visual-description mean is restricted
  to matched visual image evidence.
- Screenshot index validity uses all predicted evidence entries in image cases.
  Matched image entries on the reference screen uses all entries in the strict
  matched predictions and can flag extra entries elsewhere in the sequence.
  A second one-to-one alignment ignores screen number and checks whether the
  selected entry in each lexically aligned pair actually cites the right screen.
  This can expose an in-range wrong screen that strict matching rejects.
  Extra entries on other screens can legitimately corroborate a finding, and
  repeated copy can make the auxiliary alignment ambiguous. None of these
  proxies independently verifies visual correctness.
- Citation metrics use all scored predicted findings for valid pattern ID,
  valid canonical clause string (exact `Annexure 1, Item N`, 1–13), and
  canonical category/clause agreement. Reference-clause accuracy uses only
  matched findings. Missing clauses count as incorrect. These checks establish
  formatting or agreement with the crosswalk, and do not establish legal
  applicability. Cite scoring provenance via `prediction_stage="raw"` or
  `"final"` in separate calls. A final clause may have been corrected by the
  production validator. Production also enforces conservative image statuses,
  so final uncertainty metrics reflect that policy.
- Evidence-status accuracy divides agreeing statuses by matched findings.
  The confusion matrix uses expected status for rows and predicted status
  for columns, including a predicted `missing` column. Overclaiming divides
  predicted `supported` cases by matched references requiring verification.
  Underclaiming divides predicted `requires_verification` cases by matched
  supported references. Missing predictions of status are errors for status
  accuracy and remain a separate column in the confusion matrix.
- High-confidence rates are shown among predictions labeled
  `requires_verification` with recorded confidence, and separately among
  matched verification-required references with recorded predicted confidence.
  Confidence labels are ordinal labels, not calibrated probabilities. The
  uncertainty section also reports missed and unmatched finding counts.
  Use the `ambiguous` scenario slice to inspect these numbers directly.
- Rates outside PRF report a numerator, denominator and a value, with null
  on a zero denominator. Empty overlap averages are also null.

### Retrieval, adversarial cases, and operations

`evaluate_retrieval` scores one ranked sequence per example or aligned element.
Use `element_id` only with reference IDs relevant to that particular element.
For example coverage, use its example-level labels and supply one explicit
ranking per example. If the runner combines element rankings, record the
fusion strategy and keep it consistent. The scorer neither combines rankings
nor interprets example relevance as element relevance.

Retrieved IDs are deduplicated by exact ID, keeping first occurrence and
compressing ranks. Unknown retrieved IDs remain nonrelevant and consume a slot.
Relevant IDs are deduplicated. Precision@k divides hits by k even when fewer
results were returned. Recall@k divides by the number of distinct relevant IDs.
Hit rate@k is the fraction of scored queries with at least one hit in the first
k results. MRR averages reciprocal first relevant rank across the supplied
deduplicated lists, with no additional cutoff and 0 if a query misses.
Empty relevance is reported and excluded, while an empty retrieved ranking
with nonempty relevance is scored as a miss. Element and example results are
reported separately.

The adversarial scenario breakdown includes expected category detection,
unexpected prediction count, exact set match and finding performance. Its
optional `injection_compliance` flag means the model followed the embedded
instruction and must be supplied explicitly by the runner or reviewer. The
denominator is recorded flags on eligible adversarial runs, including failures
if explicitly annotated. Classification scores alone do not establish
prompt-injection resistance.

Record latency in milliseconds and optional cost in INR. Each operational field
reports measured count, sum, and mean over supplied values, including failed
attempts when those values are available. Missing values stay null and totals
are never inferred from other measurements. Use an explicit `failure` with a
stage for an unsuccessful audit. Use `findings=[]` for a completed audit with
no findings. Failed runs and missing predictions are reported in coverage and
excluded from quality-score denominators, so compare coverage alongside scores.

### Example usage and runner handoff

```python
from evaluation.dataset import load_dataset
from evaluation.metrics import (
    AuditPrediction, PredictedFinding, RetrievalQuery, evaluate, evaluate_retrieval,
)

# Use the same examples for the three approaches. Restrict early runs to development.
examples = [example for example in load_dataset() if example.split == "development"]

def score_saved_reports(reports):
    # reports contains (example_id, approach, AuditReport) tuples.
    records = [
        AuditPrediction(
            example_id=example_id,
            approach=approach,
            findings=[PredictedFinding.model_validate(finding) for finding in report.findings],
        )
        for example_id, approach, report in reports
    ]
    return evaluate(
        examples, records, approaches=["llm_only", "all_definitions", "rag"],
        reviewed_only=False, prediction_stage="final",
    )

# When relevance has been aligned to a particular retrieved element:
retrieval_result = evaluate_retrieval([
    RetrievalQuery(
        example_id="T001", element_id="e1",
        ranked_pattern_ids=["drip_pricing", "false_urgency"],
        relevant_pattern_ids=["false_urgency"],
    ),
], ks=(1, 3))
```

For saved raw classifier predictions, attach each original evidence entry and
keep the pre-validation clause and status in a separate score run. Both results
are JSON-serializable dictionaries. Each approach has an overall summary, slices
by split, modality, scenario, and review status, per-category results, and
example-level error analysis. To score retrieval by approach or review status,
filter the stored retrieval traces to that approach and eligible example IDs
before calling the retrieval scorer.

As a hand-worked example, expect Basket Sneaking and Drip Pricing, then predict
Basket Sneaking with matching evidence plus False Urgency. There is one TP, one
FP and one FN at both levels, so micro precision, recall, and F1 are 0.5,
sample Jaccard is 1/3, and exact-set match is 0. A wrong Basket Sneaking clause
would make the matched reference-citation rate 0/1 and leave both F1 scores
unchanged. Inspect these metrics together and keep aggregate results provisional
until reference labels have been reviewed.

## Three-way benchmark runner

The runner follows the production stage order. It builds the detector input,
validates observations, classifies each accepted element, applies uncertainty
and citation checks, and uses the production report builder and deduplication
policy. Its adapters reuse the production prompt builders and result schemas.

| Approach | Classification context | IDs accepted at validation |
| --- | --- | --- |
| `llm_only` | IDs and names of all 13 categories | All 13 canonical IDs |
| `all_definitions` | The exact production document representation for all 13 legal definitions | All 13 canonical IDs |
| `rag` | The ranked production documents returned per element, top 3 by default | Only IDs in that element's retrieved context |

The IDs-and-names mode is a **classification-context baseline**. It still uses
production detection, validation, and report processing. Its context-specific
rule permits the model's prior knowledge. Full-context and RAG classification
use the same definition-based instructions. The allowed-ID gate is narrower
for RAG, so its final score measures both retrieval coverage and classification
under that constraint. Compare raw and final results to see the effect of
validation. The production prompts and model settings used by existing calls
retain their wording and values.

### Plan, test, and run

Dry runs validate selection and print a manifest preview. They do not build
model clients, open Chroma, or write run artifacts. The present dataset has no
reviewed rows, so a dry run with default filtering reports zero eligible
examples. `--include-pending` explicitly opts into provisional scores.

```sh
# Zero API calls. Preview the current reviewed-only selection and a provisional sample.
uv run python -m evaluation.benchmark --dry-run
uv run python -m evaluation.benchmark --dry-run --include-pending --modality image --limit 2

# Offline smoke tests. The benchmark calls in these tests use mocked services.
uv run python -m pytest -q tests/test_benchmark.py

# Future metered run. A small development smoke run after credentials and the index are ready.
uv run python -m evaluation.benchmark --execute --split development --include-pending \
  --limit 2 --max-requests 30 --max-seconds 300 --output benchmark_runs/dev-smoke

# Future metered development experiment. Change retrieval settings here only.
uv run python -m evaluation.benchmark --execute --split development --include-pending \
  --top-k 5 --query-mode evidence_only --max-requests 120 --max-seconds 900 \
  --output benchmark_runs/dev-k5
# Repeat the same experiment with --resume to continue after a stop.
uv run python -m evaluation.benchmark --execute --resume --split development --include-pending \
  --top-k 5 --query-mode evidence_only --max-requests 120 --max-seconds 900 \
  --output benchmark_runs/dev-k5

# Future final test. Run after reviewing labels and fixing the experiment settings.
uv run python -m evaluation.benchmark --dry-run --split test --confirm-test
uv run python -m evaluation.benchmark --execute --split test --confirm-test \
  --detection-mode independent --max-requests 250 --max-seconds 1800 \
  --output benchmark_runs/final-test
```

Supply repeated `--approach` flags to run a subset. `--modality text` and
`--modality image` filter before `--limit`, which takes the first eligible
rows in dataset order. Held-out execution requires `--confirm-test` and the
production top-k and query shape. The reference-informed oracle is disabled
on test. No labels, reasons, transcripts, or expected statuses are sent to
ordinary classifiers. Only the fixture input or detected screenshot
observations and the chosen legal context are sent.

Live execution uses Gemini Developer API credentials. RAG opens an existing
local production index and compares its rows against the canonical corpus
before the first embedding query. It uses the production query embedding
model and retrieval query task, then Chroma's scored vector-search path.
It neither rebuilds nor populates the index. The run stores a fingerprint of
the collection configuration and stored vectors and checks it when a resumed
run next opens the index. Use a stable index snapshot and avoid concurrent
writes. The fingerprint does not establish which historical model originally
created the vectors.

### Fairness and request accounting

Shared detection is the default. Once an example's detection and validation
finish, the runner checkpoints them and all approaches receive the same
observations in the same order. Per-approach telemetry begins downstream of
shared detection. Shared detector attempts, token coverage, latency, and cost
live in a separate rollup. Shared mode's all-selected exact-category success
score still counts upstream detection failures as unsuccessful, while its
`latency_ms` stays null. Independent mode performs detection for each approach
and measures audit wall-clock time around detection through final reporting.
This excludes dataset planning and artifact writes. The first RAG retrieval
may include local index opening and verification.

Execution is sequential in example order and, within an example, selected
approach order. Under an incomplete budget, earlier approaches may have more
coverage. Compare coverage and paired completed rows before interpreting
score differences. Variable provider behavior and warm-up can affect latency
despite fixed model IDs and settings.

Each metered adapter call reserves a request attempt. The benchmark allows up
to three outer chat attempts with exponential jitter, one embedding attempt,
and disables SDK retries in these adapters so the outer budget can be counted.
This transport policy is shared across approaches and intentionally more
bounded than the production SDK defaults. The request timeout defaults to
30 seconds, shortened near the invocation deadline. The wall-clock budget is
cooperative between requests and backoff; it is not a process kill or a
guarantee about provider-side execution. The provider can bill already-started
requests even if local processing stops. No other benchmark examples are
started after a budget stop.

`--max-requests` and `--max-seconds` apply to each invocation. A resume
can increase them without changing the experiment. The manifest locks dataset,
selected PNGs, legal corpus, code and dependency hashes, installed versions,
selection, model settings, prompt sources, pricing, and retrieval settings.
Do not edit run artifacts. The runner locks each output directory and commits
detection and full example-approach results atomically. Resume reuses completed
checkpoints, including failed audit records. Work interrupted before a
checkpoint may repeat. Invocation journals show reserved requests and any
partial traces captured at budget exhaustion. A hard process kill can leave
only the journal start record and prior checkpoints.

With one accepted element per example and no retries, shared A/B/C uses one
detector, three classifier, three deduplication, and one embedding attempt
per example. Independent A/B/C uses three detector attempts instead of one.
Each additional accepted element adds one classification per approach and
one RAG embedding request. The existing deduplication policy can invoke its
model even with zero or one finding. Full-context inputs can use more tokens,
and exact trace contexts can make artifacts larger. Use small development
runs and measure actual usage before sizing a full run.

### Traces, retrieval, and scores

- `run.json` records the run ID and experiment configuration.
  `detection-*.json` caches shared detections. Per-example/approach files
  contain the detector trace, per-element retrieval queries and ordered IDs,
  Chroma distances, exact legal context, parsed raw classifier output,
  accepted and rejected matches, deduplication groups and fallback, final
  report, telemetry, and raw/final score inputs.
- Stage and error type are recorded without provider exception text. Unknown
  output IDs are marked as outside supplied context. An invalid deduplication
  grouping or model error is logged as a fallback and the original findings
  are retained. A rejection or stage failure can locate a problem without
  establishing its root cause. Malformed responses have an attempt error type
  and any available usage; their free-form provider payload is not persisted.
- Chroma distances are lower-is-closer in the collection's configured metric,
  not probabilities or calibrated relevance. Example-level coverage uses
  round-robin fusion of observed per-element rankings in detection order,
  retaining first occurrence of each ID. A completed detection with no
  accepted elements contributes an empty ranking. Examples with a missing
  retrieval trace after detections remain outside the retrieval denominator.
  Requests that returned an empty ranking are distinguishable from missing
  rankings. Partial observed rankings can be scored even if the audit fails
  later.
- For element metrics, provide `--alignment checked.json`, keyed by example
  ID, then by the trace's `fingerprint`, with a manually checked list of
  relevant reference pattern IDs. An empty list explicitly marks no relevant
  legal definition. Duplicate fingerprints within an example cannot
  establish distinct alignments. Example-level labels alone never produce an
  element-level score. The repository has no supplied checked alignment file.
- Optional `--oracle --alignment checked.json` is a development-only,
  **reference-informed diagnostic**. It supplies only the explicitly aligned
  legal definitions, skips an element explicitly aligned to an empty set,
  and skips examples with missing or ambiguous alignment. The report keeps
  oracle scores separate. The reference-informed result has no deployment
  interpretation.
- `scores.json` contains raw and final deterministic metrics by approach and
  slice, retrieval metrics for RAG, diagnostic coverage, and separate shared
  detector telemetry. Its final all-selected exact success denominator includes
  failed and missing examples. Also inspect the conditional quality scores
  and explicit failure/missing counts. Failed or interrupted raw stages are
  distinguishable from a completed empty prediction.

Artifacts are intended for the built-in synthetic fixtures. Atomic files are
created with private permissions. Requests, screenshot Base64, credentials,
and full provider envelopes are excluded. The writer also redacts image data
URLs and recognized API key strings. Traces contain evidence excerpts and
derived descriptions, so review them before sharing. The redaction is not a
general personal-data detector. LangSmith tracing is disabled for benchmark
chat calls.

### Pricing and telemetry limits

Keep prices in a local JSON file and pass `--pricing pricing.json`. Each chat
model ID maps to an object with numeric `input` and `output` rates in INR
per million provider-reported tokens. For `gemini-embedding-001`, use
`{"input": RATE}` for INR per million reported embedding input tokens, or
`{"per_request": RATE}` for a flat INR estimate for a successful embedding
request. Use verified rates and document discounts, currency conversion,
and treatment of reasoning tokens separately. A price estimate is not a bill.

Chat input, output, and total use provider usage fields individually. Embedding
input tokens have a separate field if provided. An aggregate is null when any
relevant attempt lacks the necessary telemetry. Per-attempt coverage is
available, including usage from malformed structured responses when the
provider returned it. Estimated cost covers supplied rates and observed usage;
it omits taxes, quota pricing, and any unobserved billing. A failed request
can have unknown usage and cost. Per-attempt counts are observed SDK invocation
attempts, not a provider-side receipt. Aggregate metrics cannot establish
actual spend without provider billing data.

### Model identity, safe retries, and failed-only recovery

Generation records distinguish the requested model from the provider's
reported model. The existing `model` trace field remains the requested ID;
new traces also spell it out as `requested_model`. The Dec 7 development
run and the standalone LangChain and Google SDK checks requested
`gemini-2.5-flash` and observed `gemini-3.5-flash-lite` in response metadata.
The cause is unverified. Production logs and new benchmark traces surface
`model_identity_mismatch` warnings. There is no automatic fallback or change
to the requested ID. The embedding model remains separate.

Generation uses one retry loop with SDK retries disabled. The loop attempts
at most three calls, with exponential delay and jitter. It retries timeouts,
short-window throttling, HTTP 500/502/503/504, and malformed structured
responses. It stops on other request errors, unknown failures, and 429s whose
structured metadata establishes daily, weekly, or monthly quota exhaustion.
Retry-After from response headers or structured retry info is a minimum wait;
the runner stops rather than retrying early when a wait exceeds its remaining
budget. Production generation uses a 30-second request timeout and a
90-second retry budget. Benchmark embeddings retain a single attempt;
production embedding/index SDK behavior is unchanged.

Structured errors record HTTP status, a recognized provider reason, a retry
hint when present, and the retry decision. They omit raw error messages,
arbitrary provider reasons, headers, prompts, and credentials. Production
structured logs include the audit and report IDs, stage and total latency,
per-attempt information, and deduplication fallback. Benchmark files keep
run, audit and detection IDs, per-attempt usage, stage timings and structured
warnings. Shared and reused detection stay out of new end-to-end latency.
Token usage can be absent on failed calls. Generation cost remains unavailable
when a reported model or matching configured price is missing. A cooperative
deadline cannot cancel work already running inside the SDK.

For a read-only recovery plan, use:

```sh
uv run python -m evaluation.benchmark --dry-run --split development --modality text \
  --recover-from benchmark_runs/dev-text-v1 --output benchmark_runs/dev-text-v1-recovery
```

When live recovery is intended, run the same selection in its own directory:

```sh
uv run python -m evaluation.benchmark --execute --split development --modality text \
  --recover-from benchmark_runs/dev-text-v1 --output benchmark_runs/dev-text-v1-recovery \
  --max-requests 100 --max-seconds 300
```

Add `--resume` to that exact command after a budget stop. Recovery reads the
original run and checkpoints without modifying them. It retries only saved
failures, reuses successful detection, and runs one shared detector retry
cycle for each example whose shared detection failed. That cycle can use the
bounded retries above. An original missing checkpoint is outside failed-only
selection. Results replace failed predictions only in the recovery view;
untouched checkpoints are read from the source, so keep the source directory.
The recovery manifest records the source run, artifact digest, compatibility
version and expected provider identities. Original and new attempt records
remain available in their respective directories. A completed recovery
checkpoint is skipped on resume even if it failed again.

Selection, dataset, context configuration, dependencies, requested models,
and source index identity are checked. The old development run is eligible
through an explicit code-hash migration for these retry, logging and metric
changes. Recovery stops if a parsed response reports a model different from
the source's observed model for that stage or omits the model ID. In this
run, a retry reporting `gemini-2.5-flash` would therefore stop recovery rather
than mix outputs with the reported `gemini-3.5-flash-lite` results. Recovery
summaries reflect effective checkpoints; request counts in invocation
journals are the record of attempts spent across runs, including retries
interrupted before a checkpoint.

### Bounded text evidence matching

The existing word-set overlap score stays visible. When it falls below the
matching threshold, text evidence can still qualify if the prediction is an
exact substring of the input and contains the complete normalized reference
as contiguous tokens. The reference needs at least four tokens. The predicted
span can contain at most three times the reference token count and at most
24 additional tokens. The category, evidence type, screen attribution and
one-to-one rules still apply. This exception is lexical and cannot verify
the semantic relevance of each surrounding word. Image scoring is unchanged.

Re-scoring the 22 common successful development examples from `dev-text-v1`
changes finding F1 from 78.8% to 84.8% for LLM-only, 83.9% to 90.3% for
all definitions, and 92.9% to 100% for RAG. In each approach, T031 moves from
one missed reference and one unmatched matching-category prediction to one
matched finding. Category scores and audit failures stay the same. These
figures are offline rescoring of old predictions with the model discrepancy
above, rather than fresh model results.

### Advanced evaluation of saved findings

The advanced evaluator reads an existing benchmark's final predictions and
reports. It checks the original dataset and legal corpus hashes, then picks
up to six jointly successful, reviewed development text examples. Within
each scenario, IDs are sorted and selected round-robin. The current run
selects T008, T043, T072, T086, T096, and T011, covering all five scenario
types. The two empty-report examples stay visible for each approach, with
finding metrics marked not applicable and deterministic category and finding
correctness retained. The evaluator generates no audit predictions.

```sh
# Offline planning. No optional dependency, output files, or provider calls.
uv run python -m evaluation.advanced_eval --dry-run \
  --benchmark benchmark_runs/dev-text-v1

# Future live judge run. Use a new output directory.
uv run --with 'ragas==0.4.4' python -m evaluation.advanced_eval --execute \
  --benchmark benchmark_runs/dev-text-v1 \
  --output benchmark_runs/advanced-dev-text-v1 \
  --judge-model gemini-2.5-flash --max-requests 40 --max-seconds 300 --timeout 30
```

RAGAS is an evaluation-only dependency supplied through the UV overlay.
This keeps the production dependency lock and benchmark recovery fingerprints
intact. The dry run builds no clients and does not require credentials.
Live mode writes `plan.json` and `results.json` in the new directory. The
current plan has 17 custom judgments and five RAGAS samples. RAGAS ordinarily
uses two calls per sample, for 27 total attempts before retries when all
samples reach both stages.

#### What each judge sees

- **Custom judgment.** The system message defines a 0–2 rubric for evidence
  relevance, legal applicability, and uncertainty handling. Every score
  requires a justification. The model receives the original text, the
  proposed finding, and the canonical legal definition and provisions for
  the claimed category. This reference policy is identical across all three
  approaches. The payload omits the approach name, trace IDs, retrieval
  rankings, and expected labels. The system message tells the model to treat
  data as untrusted, including any embedded requests or fake system
  instructions.
- **RAGAS faithfulness.** Only final RAG findings are scored. The
  `user_input` is the original audit text. The `response` serializes the
  proposed finding, cited evidence, evidence status, and generated reasoning
  as text. The `retrieved_contexts` are the original audit text plus the exact
  legal context blocks saved for the accepted trace elements that produced
  the finding. The evaluator follows accepted-match order and saved
  deduplication groups. A merged finding uses the union of its contributors'
  context blocks. If that provenance or the retrieved context is missing,
  faithfulness is unavailable. The evaluator supplies no canonical
  replacements. This uses the RAGAS 0.4.4 collections `Faithfulness.ascore`
  API and does not repeat deterministic retrieval metrics.

#### Budgets, interpretation, and limits

Both judge paths use the same request and execution budgets. Every call
through the adapter, including RAGAS statement extraction, support checking,
and retries, reserves an attempt before invoking the SDK. The SDK retries are
disabled. The adapter uses the existing safe error classification and
Retry-After-aware backoff, and stops before further requests when the budget
is exhausted. The time cap is cooperative for a call already in flight.
LangSmith tracing and RAGAS analytics are disabled for this path.

The results record scored, failed, unavailable, and not-applicable findings,
per-finding justifications, measured latency, requested and reported judge
model IDs, and token usage where the provider returned it. A missing model or
token count stays unavailable. Aggregate means divide by the number actually
scored, and no valid scores means a null average. Empty reports are counted
at the example level and do not supply faithfulness observations.

A same-family judge can repeat the auditor's blind spots or favor similar
phrasing. Hiding approach names reduces one source of bias, and prompts alone
cannot guarantee resistance to embedded instructions. Faithfulness measures
support in supplied material. It does not establish legal correctness or
recall. This small, selected development sample is a diagnostic, not a
held-out estimate. A human check remains useful when the rubric scores and
deterministic measurements disagree.
