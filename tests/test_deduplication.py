import pytest

from reports.report import (
    AuditFinding,
    AuditEvidence,
    create_audit_summary
)

from reports.deduplication import (
    FindingGroup,
    DeduplicationResult,
    validate_groups,
    merge_findings,
    reassign_finding_ids,
    unique_evidence
)

import reports.deduplication as deduplication

#A fixture is a reusable function that prepares data or resources required by your tests.
@pytest.fixture
def sample_findings():

    finding_1 = AuditFinding(
        finding_id="F001",
        pattern_id="false_urgency",
        pattern_name="False Urgency",
        clause="Annexure 1, Item 1",
        evidence=[
            AuditEvidence(
                content="Only 2 items left!",
                evidence_type="textual",
                verification_method="exact_text_match"
            )
        ],
        reasoning="The statement creates urgency.",
        confidence="medium",
        evidence_status="requires_verification",
        missing_evidence=["Actual inventory levels"],
        suggested_fix="Use genuine scarcity claims."
    )

    finding_2 = AuditFinding(
        finding_id="F002",
        pattern_id="basket_sneaking",
        pattern_name="Basket Sneaking",
        clause="Annexure 1, Item 2",
        evidence=[
            AuditEvidence(
                content="Travel insurance: ₹199",
                evidence_type="textual",
                verification_method="exact_text_match"
            )
        ],
        reasoning="An additional paid service is included.",
        confidence="medium",
        evidence_status="requires_verification",
        missing_evidence=["Explicit user consent"],
        suggested_fix="Obtain explicit user consent."
    )

    finding_3 = AuditFinding(
        finding_id="F003",
        pattern_id="basket_sneaking",
        pattern_name="Basket Sneaking",
        clause="Annexure 1, Item 2",
        evidence=[
            AuditEvidence(
                content="[✓] Yes, protect my purchase.",
                evidence_type="textual",
                verification_method="exact_text_match"
            )
        ],
        reasoning="The checkbox is selected.",
        confidence="low",
        evidence_status="requires_verification",
        missing_evidence=["Default checkbox state"],
        suggested_fix="Obtain explicit user consent."
    )

    return [
        finding_1,
        finding_2,
        finding_3
    ]

def test_validate_correct_groups(sample_findings):

    result = DeduplicationResult(
        groups=[
            FindingGroup(
                finding_ids=["F001"]
            ),
            FindingGroup(
                finding_ids=["F002", "F003"]
            )
        ]
    )

    is_valid = validate_groups(
        sample_findings,
        result
    )

    assert is_valid is True

def test_merge_duplicate_findings(sample_findings):

    result = DeduplicationResult(
        groups=[
            FindingGroup(
                finding_ids=["F001"]
            ),
            FindingGroup(
                finding_ids=["F002", "F003"]
            )
        ]
    )

    merged = merge_findings(
        sample_findings,
        result
    )

    assert len(merged) == 2

    assert merged[1].pattern_id == "basket_sneaking"

    assert [
        item.content
        for item in merged[1].evidence
    ] == [
        "Travel insurance: ₹199",
        "[✓] Yes, protect my purchase."
    ]

    assert merged[1].confidence == "low"

    assert merged[1].evidence_status == (
        "requires_verification"
    )

@pytest.mark.parametrize(
    "group_ids",
    [
        # Unknown finding ID
        [["F001"], ["F002", "F003"], ["F999"]],

        # Repeated finding ID
        [["F001"], ["F002", "F003"], ["F002"]],

        # Missing finding ID
        [["F001"], ["F002"]],

        # Mixed legal categories
        [["F001", "F002"], ["F003"]],

        # Empty group
        [["F001"], ["F002", "F003"], []]
    ],
    ids=[
        "unknown_id",
        "repeated_id",
        "missing_id",
        "mixed_categories",
        "empty_group"
    ]
)
def test_validate_invalid_groups(
    sample_findings,
    group_ids
):

    result = DeduplicationResult(
        groups=[
            FindingGroup(finding_ids=ids)
            for ids in group_ids
        ]
    )

    is_valid = validate_groups(
        sample_findings,
        result
    )

    assert is_valid is False

def test_merge_invalid_groups_fallback(sample_findings):

    result = DeduplicationResult(
        groups=[
            FindingGroup(finding_ids=["F001"]),
            FindingGroup(finding_ids=["F002"])
        ]
    )

    merged = merge_findings(
        sample_findings,
        result
    )

    assert merged == sample_findings

def test_reassign_finding_ids(sample_findings):

    findings = [
        sample_findings[0].model_copy(
            update={"finding_id": "F001"}
        ),
        sample_findings[1].model_copy(
            update={"finding_id": "F005"}
        ),
        sample_findings[2].model_copy(
            update={"finding_id": "F008"}
        )
    ]

    updated = reassign_finding_ids(findings)

    assert [
        finding.finding_id
        for finding in updated
    ] == ["F001", "F002", "F003"]

    assert [
        finding.finding_id
        for finding in findings
    ] == ["F001", "F005", "F008"]

    for original, new in zip(findings, updated):

        assert original.model_dump(
            exclude={"finding_id"}
        ) == new.model_dump(
            exclude={"finding_id"}
        )

def test_summary_after_merging(sample_findings):

    result = DeduplicationResult(
        groups=[
            FindingGroup(finding_ids=["F001"]),
            FindingGroup(finding_ids=["F002", "F003"])
        ]
    )

    merged = merge_findings(
        sample_findings,
        result
    )

    final_findings = reassign_finding_ids(
        merged
    )

    summary = create_audit_summary(
        findings=final_findings,
        rejected_elements_count=0,
        rejected_matches_count=0
    )

    assert summary.total_findings == 2

    assert summary.supported_findings == 0

    assert summary.requires_verification == 2

    assert summary.unique_patterns == 2

    assert summary.rejected_elements == 0

    assert summary.rejected_matches == 0

#we replace structured_llm with our fake FailingLLM object.
def test_deduplication_api_failure(
    sample_findings,
    monkeypatch
):

    class FailingLLM:

        def invoke(self, prompt):

            raise RuntimeError(
                "Simulated API failure"
            )

    monkeypatch.setattr(
        deduplication,
        "structured_llm",
        FailingLLM()
    )

    result = deduplication.identify_duplicate_findings(
        sample_findings
    )

    assert [
        group.finding_ids
        for group in result.groups
    ] == [
        ["F001"],
        ["F002"],
        ["F003"]
    ]

def test_unique_evidence_preserves_sources():

    evidence_1 = AuditEvidence(
        content="Insurance",
        evidence_type="textual",
        source_screen=2,
        verification_method="model_extracted"
    )

    evidence_2 = AuditEvidence(
        content="Insurance",
        evidence_type="textual",
        source_screen=3,
        verification_method="model_extracted"
    )

    evidence_3 = evidence_1.model_copy()

    result = unique_evidence([
        evidence_1,
        evidence_2,
        evidence_3
    ])

    assert len(result) == 2

    assert result == [
        evidence_1,
        evidence_2
    ]