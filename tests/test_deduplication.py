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

