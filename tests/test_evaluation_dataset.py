from collections import Counter
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from evaluation.dataset import Example, assign_splits, load_dataset, validate_dataset
from evaluation.mock_screens import SPEC, transcript
from evaluation.review import write_review


@pytest.fixture(scope="module")
def examples():
    return load_dataset()


def test_dataset_contract(examples):
    validate_dataset(examples)
    assert Counter(e.split for e in examples) == {"development": 36, "test": 84}
    assert assign_splits(list(reversed(examples))) == {e.example_id: e.split for e in examples}
    assert any(
        count > 1
        for e in examples
        for count in Counter(f.pattern_id for f in e.expected_findings).values()
    )


def test_screenshot_sources_and_transcripts(examples):
    mocks = {row["example_id"]: row for row in json.loads(SPEC.read_text(encoding="utf-8"))}
    image_examples = [e for e in examples if e.input_type == "image"]
    assert set(mocks) == {e.example_id for e in image_examples}
    for e in image_examples:
        mock = mocks[e.example_id]
        assert e.screen_transcripts == [transcript(mock, screen) for screen in mock["screens"]]
        assert e.source_reference == f"mock_screens.json#{e.example_id}"
    assert {len(e.screenshot_paths) for e in image_examples} == {1, 2, 3}


@pytest.mark.parametrize("mutation", [
    "unseen_evidence", "invalid_text_modality", "wrong_source_screen",
    "supported_image", "negative_with_findings",
])
def test_schema_rejects_inconsistent_annotations(examples, mutation):
    input_type = "image" if mutation in {"wrong_source_screen", "supported_image"} else "text"
    data = next(e.model_dump() for e in examples
                if e.input_type == input_type and e.primary_scenario == "clear_positive")
    first = data["expected_findings"][0]
    if mutation == "unseen_evidence":
        first["evidence"] = "Missing from fixture"
    elif mutation == "invalid_text_modality":
        data["screenshot_paths"] = ["screenshots/unknown.png"]
    elif mutation == "wrong_source_screen":
        first["source_screen"] = 9
    elif mutation == "supported_image":
        first.update(evidence_status="supported", missing_evidence=[])
    else:
        data["primary_scenario"] = "legitimate_negative"
    with pytest.raises(ValidationError):
        Example.model_validate(data)


def test_duplicate_and_clause_checks(examples):
    with pytest.raises(ValueError, match="Duplicate example ID"):
        validate_dataset([*examples, examples[0]])
    candidate = examples[0].model_copy(deep=True)
    candidate.expected_findings[0].clause = "Annexure 1, Item 13"
    with pytest.raises(ValueError, match="invalid pattern/clause"):
        validate_dataset([candidate, *examples[1:]])


def test_near_duplicate_across_scenario_groups(examples):
    candidate = examples[0].model_copy(update={
        "example_id": "T999",
        "scenario_group": "new-family",
        "text": examples[0].text + " The checkout was open.",
    })
    with pytest.raises(ValueError, match="Near duplicate"):
        validate_dataset([*examples, candidate])


def test_screenshot_path_order_is_checked(examples):
    candidate = next(e.model_copy(deep=True) for e in examples if len(e.screenshot_paths) > 1)
    candidate.screenshot_paths.reverse()
    with pytest.raises(ValueError, match="invalid screenshot path or sequence"):
        validate_dataset([candidate])


def test_review_sheet_is_current(tmp_path):
    generated = tmp_path / "review.md"
    write_review(generated)
    committed = Path(__file__).resolve().parents[1] / "evaluation" / "review.md"
    assert generated.read_bytes() == committed.read_bytes()


def test_related_examples_must_stay_together(examples):
    family = next(e.scenario_group for e in examples if e.example_id == "T010")
    pair = [e for e in examples if e.scenario_group == family]
    assert {e.input_type for e in pair} == {"text", "image"}
    opposite = "test" if pair[0].split == "development" else "development"
    with pytest.raises(ValueError, match="Scenario group crosses"):
        validate_dataset([pair[0].model_copy(update={"split": opposite}), pair[1]])
