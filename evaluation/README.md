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

