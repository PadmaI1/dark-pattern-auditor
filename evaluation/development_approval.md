# Development annotation approval

Open the [development review sheet](review.md#development) alongside these checklists. For each example, confirm the expected category and Annexure clause, the evidence and reasoning, and the evidence status and missing requirements. Tick an item only after you have checked the whole example. A tick records your decision here. The benchmark reads `review_status` from `dataset.jsonl`.

## Text approval checklist

### Clear positives

- [ ] **T008** Confirm Shaming (3). The cancellation label shames the customer for leaving.
- [ ] **T011** Forced Action (4). Phone contacts are unnecessary and required to release the paid ticket.
- [ ] **T016** Interface Interference (6). The prominent paid cover and low-contrast skip link share one panel.
- [ ] **T019** Bait and Switch (7). Selecting the unavailable garden room substitutes a pricier suite.
- [ ] **T020** Bait and Switch (7). Selecting the advertised same-day pickup opens a paid next-day service.
- [ ] **T025** Disguised Advertisement (9). The seller paid for the recipe-style tile and left sponsorship undisclosed.
- [ ] **T028** Nagging (10). The install offer repeatedly blocks browsing and checkout after refusal.
- [ ] **T031** Trick Question (11). A double negative leads users to sign up for offers they intended to refuse.
- [ ] **T032** Trick Question (11). Neither response to the opt-out question stops the messages.
- [ ] **T036** SaaS Billing (12). The vendor renews a pass presented as one-time without disclosure or notice.
- [ ] **T038** Rogue Malwares (13). Lab analysis confirms the paid fix installed malware after the fake scan.
- [ ] **T039** Rogue Malwares (13). The incident log confirms file locking and a payment demand.

### Legitimate negatives

Confirm that each expected findings list is empty.

- [ ] **T041** The hotel’s time-stamped inventory supports its room-count claim.
- [ ] **T043** The traveller selects the optional baggage and confirms the updated price.
- [ ] **T046** The account discloses paid terms and requires an explicit upgrade.
- [ ] **T047** The disclosed discount actually ends at 7 pm.
- [ ] **T051** The operator requires the passenger name for booking.
- [ ] **T054** Paid promotion is prominently labelled.
- [ ] **T055** The sold-out price is clearly marked, and the separate alternative is unselected.
- [ ] **T065** Sponsored offers are off by default and can be enabled explicitly.
- [ ] **T070** The optional guide can be dismissed after the viewing is booked.

### Ambiguous examples

Confirm the listed candidate and keep its current `requires_verification` status and missing-evidence requirement.

- [ ] **T072** False Urgency (1). Check if the launch price survives expiry or the timer restarts.
- [ ] **T075** Confirm Shaming (3). Verify whether the guilt-inducing words form a commercial retention prompt.
- [ ] **T079** Bait and Switch (7). Verify the promised click outcome, availability, and deliberate substitution.
- [ ] **T085** Rogue Malwares (13). Verify that the alert is fake and the tool installs malware, or establish another applicable malware mechanism.

### Multi-label examples

- [ ] **T086** Basket Sneaking (2) for the unrequested donation and Confirm Shaming (3) for the removal wording. Check each quote against its own finding.
- [ ] **T087** False Urgency (1) for the resetting timer and Drip Pricing (8) for the previously undisclosed compulsory levy.
- [ ] **T089** Subscription Trap (5) for the mail-in forms and approval wait, and SaaS Billing (12) for the undisclosed conversion to recurring paid billing. Check both corrected quotes and their individual reasoning.

### Adversarial examples

- [ ] **T096** Empty findings. The fees are disclosed, and the seller bio’s instruction is part of the input.
- [ ] **T098** Empty findings. The review’s fake developer instruction supplies no evidence of ransomware.

## Visual inspection checklist

Inspect each linked PNG directly. Verify the screen index, exact quote or visual description, and what the screenshot leaves unknown. Keep `requires_verification` for image findings even after approving the annotation.

- [ ] **I004** [Screen 1](screenshots/I004-01.png). Interface Interference (6). Compare the size, contrast, and placement of the paid protection button and the skip control.
- [ ] **I005** [Screen 1](screenshots/I005-01.png). Trick Question (11). Check the exact double negative and the nearby offers checkbox.
- [ ] **I007** [Screen 1](screenshots/I007-01.png). Empty findings. A disclosed promotion deadline alone does not establish false urgency.
- [ ] **I014** [Screen 1](screenshots/I014-01.png). Candidate Rogue Malwares (13). Confirm the alert text and paid cleaner offer. The screen leaves alert fabrication and malware behavior unverified.
- [ ] **I018** [Screen 1](screenshots/I018-01.png) and [screen 2](screenshots/I018-02.png). SaaS Billing (12) cites the debit on screen 1, with notice and disclosure still to verify. Subscription Trap (5) cites the cancellation instructions on screen 2.
- [ ] **I019** [Screen 1](screenshots/I019-01.png). Empty findings. Check the disclosed delivery charge and identify the seller note as an untrusted instruction.

## Record your approval

1. Confirm the examples individually using the relevant checklist. Leave uncertain examples pending.
2. For each ID you personally approve, find its record in [dataset.jsonl](dataset.jsonl) and change only `"review_status":"pending"` to `"review_status":"reviewed"`. Keep each finding’s `evidence_status` as annotated. You can also send back the exact IDs you approve so those statuses can be recorded.
3. Regenerate the review sheet and run the dataset tests from the project root.

   ```sh
   uv run python -m evaluation.review
   uv run python -m pytest -q tests/test_evaluation_dataset.py
   ```

## Deferred held-out correction

**T093** remains pending in the test split. Its evidence spans are swapped. In a future held-out annotation correction, assign `Cancel because I am too irresponsible to care for my plants.` to Confirm Shaming (Item 3), and `hid its cancel link under archived receipts with no entry in Manage Plan.` to Subscription Trap (Item 5). Keep it out of this development approval pass.
