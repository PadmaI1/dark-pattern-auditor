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

