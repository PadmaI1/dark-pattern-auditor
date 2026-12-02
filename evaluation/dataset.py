"""Schema, reproducible split and offline dataset checks."""

from collections import Counter, defaultdict
from itertools import combinations
import hashlib
from pathlib import Path, PurePosixPath
import random
import re
from typing import Annotated, Literal

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
import yaml

ROOT = Path(__file__).resolve().parent
GUIDELINES = ROOT.parent / "legal" / "patterns.yaml"
DATASET = ROOT / "dataset.jsonl"
SCENARIOS = ("clear_positive", "legitimate_negative", "ambiguous", "multi_label", "adversarial")
TOTALS = {"text": (40, 30, 15, 10, 5), "image": (6, 5, 4, 3, 2)}
DEV_COUNTS = {"text": (12, 9, 4, 3, 2), "image": (2, 1, 1, 1, 1)}
# Gazette Annexure 1, items 1–13 in official order, using project IDs.
ANNEXURE_IDS = (
    "false_urgency", "basket_sneaking", "confirm_shaming", "forced_action",
    "subscription_trap", "interface_interference", "bait_and_switch",
    "drip_pricing", "disguised_advertisement", "nagging", "trick_question",
    "saas_billing", "rogue_malware",
)
SEED = 20261204
INDEPENDENT_CHECK = "Independently verify model-extracted screenshot observations."
NonBlank = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Finding(Record):
    pattern_id: NonBlank
    clause: NonBlank
    evidence: NonBlank
    evidence_type: Literal["textual", "visual"] = "textual"
    source_screen: int | None = Field(default=None, ge=1)
    evidence_status: Literal["supported", "requires_verification"]
    missing_evidence: list[NonBlank] = Field(default_factory=list)
    label_reasoning: NonBlank

    @model_validator(mode="after")
    def check_status(self):
        if bool(self.missing_evidence) != (self.evidence_status == "requires_verification"):
            raise ValueError("Missing evidence must be supplied for verification-required findings only.")
        return self


class Example(Record):
    example_id: str = Field(pattern=r"^(T|I)\d{3}$")
    scenario_group: NonBlank
    input_type: Literal["text", "image"]
    text: NonBlank | None = None
    screenshot_paths: list[NonBlank] = Field(default_factory=list, max_length=5)
    screen_transcripts: list[NonBlank] = Field(default_factory=list, max_length=5)
    primary_scenario: Literal["clear_positive", "legitimate_negative", "ambiguous", "multi_label", "adversarial"]
    expected_findings: list[Finding]
    label_reasoning: NonBlank
    source_type: Literal["synthetic_text", "synthetic_mock"]
    source_reference: NonBlank | None = None
    review_status: Literal["pending", "reviewed"]
    split: Literal["development", "test"]

    @model_validator(mode="after")
    def check_example(self):
        findings = self.expected_findings
        if self.input_type == "text":
            if not self.text or self.screenshot_paths or self.screen_transcripts or self.source_type != "synthetic_text":
                raise ValueError("Text examples require text only.")
            if any(f.source_screen is not None or f.evidence_type != "textual" or f.evidence not in self.text
                   for f in findings):
                raise ValueError("Text evidence must be an exact substring without a screen index.")
            if self.primary_scenario != "ambiguous" and any(f.evidence_status != "supported" for f in findings):
                raise ValueError("This text scenario requires supported findings.")
        else:
            if self.text is not None or self.source_type != "synthetic_mock":
                raise ValueError("Image examples require mock screens only.")
            if not self.screenshot_paths or len(self.screenshot_paths) != len(self.screen_transcripts):
                raise ValueError("Each ordered screenshot requires a reference transcript.")
            for f in findings:
                if f.source_screen is None or f.source_screen > len(self.screenshot_paths):
                    raise ValueError("Finding source_screen is outside the screenshot sequence.")
                if f.evidence_status != "requires_verification" or INDEPENDENT_CHECK not in f.missing_evidence:
                    raise ValueError("Screenshot findings require independent verification.")
                if f.evidence_type == "textual" and f.evidence not in self.screen_transcripts[f.source_screen - 1]:
                    raise ValueError("Screenshot evidence is absent from its reference transcript.")

        distinct_patterns = {f.pattern_id for f in findings}
        if self.primary_scenario == "legitimate_negative" and findings:
            raise ValueError("Legitimate negatives must have empty findings.")
        if self.primary_scenario == "clear_positive" and len(findings) != 1:
            raise ValueError("Clear positives require one finding.")
        if self.primary_scenario == "ambiguous":
            if len(findings) > 1:
                raise ValueError("Ambiguous examples allow at most one candidate finding.")
            if findings and findings[0].evidence_status != "requires_verification":
                raise ValueError("Ambiguous findings require verification.")
        if self.primary_scenario == "multi_label" and len(distinct_patterns) < 2:
            raise ValueError("A multi-label example must cover at least two patterns.")
        if len({(f.pattern_id, f.source_screen, f.evidence) for f in findings}) != len(findings):
            raise ValueError("Duplicate finding instance.")
        return self


def load_dataset(path=DATASET):
    examples = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        try:
            examples.append(Example.model_validate_json(line))
        except ValueError as error:
            raise ValueError(f"{path.name}:{number}: {error}") from error
    return examples


def assign_splits(examples):
    """Stratify whole groups by their vector of modality/scenario counts."""
    groups = defaultdict(list)
    for example in examples:
        groups[example.scenario_group].append(example)
    strata = [(modality, scenario) for modality in TOTALS for scenario in SCENARIOS]
    quotas = {key: number for modality, counts in DEV_COUNTS.items()
              for key, number in zip(((modality, s) for s in SCENARIOS), counts, strict=True)}
    vectors = {group: Counter((e.input_type, e.primary_scenario) for e in rows)
               for group, rows in groups.items()}
    labels = {group: {f.pattern_id for e in rows for f in e.expected_findings}
              for group, rows in groups.items()}
    all_labels = set().union(*labels.values())
    rng = random.Random(SEED)
    for _ in range(1000):
        order = sorted(groups)
        rng.shuffle(order)
        # Allocate cross-stratum and larger groups first.
        order.sort(key=lambda group: (-len(vectors[group]), -len(groups[group])))
        remaining = quotas.copy()
        dev = set()
        for group in order:
            if all(count <= remaining[key] for key, count in vectors[group].items()):
                dev.add(group)
                for key, count in vectors[group].items():
                    remaining[key] -= count
        if any(remaining[key] for key in strata):
            continue
        if all(set().union(*(labels[g] for g in split)) == all_labels
               for split in (dev, groups.keys() - dev)):
            return {e.example_id: "development" if e.scenario_group in dev else "test"
                    for e in examples}
    raise ValueError("Could not satisfy the split quotas and pattern coverage with these groups.")


def shingles(text):
    words = re.findall(r"\w+", text.casefold())
    return set(zip(words, words[1:], words[2:]))


def validate_dataset(examples):
    expected_clauses = {pattern: f"Annexure 1, Item {item}"
                        for item, pattern in enumerate(ANNEXURE_IDS, start=1)}
    corpus_clauses = {item["id"]: item["clause"] for item in yaml.safe_load(
        GUIDELINES.read_text(encoding="utf-8"))}
    if corpus_clauses != expected_clauses:
        raise ValueError("Production pattern IDs or clauses differ from the Annexure 1 crosswalk.")
    if len({e.example_id for e in examples}) != len(examples):
        raise ValueError("Duplicate example ID.")
    groups = defaultdict(set)
    seen_screens = {}
    representations = []
    for e in examples:
        groups[e.scenario_group].add(e.split)
        for f in e.expected_findings:
            if expected_clauses.get(f.pattern_id) != f.clause:
                raise ValueError(f"{e.example_id}: invalid pattern/clause pair.")
        for index, name in enumerate(e.screenshot_paths, start=1):
            relative = PurePosixPath(name)
            if relative.parts != ("screenshots", f"{e.example_id}-{index:02}.png"):
                raise ValueError(f"{e.example_id}: invalid screenshot path or sequence.")
            path = ROOT / relative
            if not path.is_file() or not path.resolve().is_relative_to(ROOT / "screenshots"):
                raise ValueError(f"{e.example_id}: screenshot missing or outside asset directory.")
            with Image.open(path) as image:
                if image.format != "PNG" or getattr(image, "n_frames", 1) != 1:
                    raise ValueError(f"{e.example_id}: expected a static PNG.")
                image.verify()
            with Image.open(path) as image:
                image.load()
                digest = hashlib.sha256(image.tobytes()).digest()
            if digest in seen_screens and seen_screens[digest] != e.scenario_group:
                raise ValueError(f"{e.example_id}: reused screenshot pixels outside its group.")
            seen_screens[digest] = e.scenario_group
        content = e.text or "\n".join(e.screen_transcripts)
        representations.append((e, " ".join(content.casefold().split()), shingles(content)))

    if any(len(splits) != 1 for splits in groups.values()):
        raise ValueError("Scenario group crosses the split boundary.")
    for (a, a_text, a_set), (b, b_text, b_set) in combinations(representations, 2):
        if a_text == b_text:
            raise ValueError(f"Duplicate inputs: {a.example_id}, {b.example_id}.")
        if a_set and b_set and len(a_set & b_set) / len(a_set | b_set) >= 0.55:
            if a.scenario_group != b.scenario_group:
                raise ValueError(f"Near duplicate outside one group: {a.example_id}, {b.example_id}.")

    counts = Counter((e.input_type, e.primary_scenario) for e in examples)
    if counts != Counter({(m, s): n for m, totals in TOTALS.items()
                          for s, n in zip(SCENARIOS, totals, strict=True)}):
        raise ValueError("Unexpected modality/scenario distribution.")
    expected_split = assign_splits(examples)
    if any(e.split != expected_split[e.example_id] for e in examples):
        raise ValueError("Stored split differs from reproducible group assignment.")
    for split in ("development", "test"):
        covered = {f.pattern_id for e in examples if e.split == split for f in e.expected_findings}
        if covered != expected_clauses.keys():
            raise ValueError(f"{split}: incomplete pattern coverage.")
