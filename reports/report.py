from typing import Literal
from pydantic import BaseModel, Field

from reports.remediation import get_suggested_fix

from uuid import uuid4
from datetime import datetime, timezone

class AuditEvidence(BaseModel):

    content: str

    evidence_type: Literal[
        "textual",
        "visual"
    ]

    source_screen: int | None = Field(
        default=None,
        ge=1
    )

    verification_method: Literal[
        "exact_text_match",
        "model_extracted"
    ]

class AuditFinding(BaseModel):

    finding_id: str

    pattern_id: str
    pattern_name: str
    clause: str

    evidence: list[AuditEvidence]

    reasoning: str

    confidence: Literal["high", "medium", "low"]

    evidence_status: Literal[
        "supported",
        "requires_verification"
    ]

    missing_evidence: list[str]

    suggested_fix: str

class AuditSummary(BaseModel):

    total_findings: int

    supported_findings: int

    requires_verification: int

    unique_patterns: int

    rejected_elements: int

    rejected_matches: int

class AuditReport(BaseModel):

    report_id: str

    created_at: str

    input_type: Literal["text", "image", "mixed"]

    summary: AuditSummary

    findings: list[AuditFinding]

    disclaimer: str = Field(
        default=(
            "This report is an automated screening "
            "assessment of potential dark patterns. "
            "It does not constitute legal advice or "
            "a determination of legal non-compliance."
        )
    )

def create_audit_evidence(element):

    source_screen = element.get("source_screen")

    return AuditEvidence(
        content=element["evidence"],

        evidence_type=element.get(
            "evidence_type",
            "textual"
        ),

        source_screen=source_screen,

        verification_method=(
            "model_extracted"
            if source_screen is not None
            else "exact_text_match"
        )
    )

def create_audit_findings(raw_findings):

    audit_findings = []

    for index, finding in enumerate(raw_findings, start=1):

        element = finding["element"]
        match = finding["match"]

        audit_finding = AuditFinding(
            finding_id=f"F{index:03d}",
            pattern_id=match["pattern_id"],
            pattern_name=match["pattern_name"],
            clause=match["clause"],
            evidence=[
                create_audit_evidence(observation)
                for observation in [element, *finding.get("supporting_evidence", ())]
            ],
            reasoning=match["reasoning"],
            confidence=match["confidence"],
            evidence_status=match["evidence_status"],
            missing_evidence=match["missing_evidence"],
            suggested_fix=get_suggested_fix(
                match["pattern_id"]
            )
        )

        audit_findings.append(audit_finding)

    return audit_findings

def create_audit_summary(
    findings,
    rejected_elements_count,
    rejected_matches_count
):

    supported_count = sum(
        1 for finding in findings
        if finding.evidence_status == "supported"
    )

    verification_count = sum(
        1 for finding in findings
        if finding.evidence_status == "requires_verification"
    )

    unique_patterns = {
        finding.pattern_id
        for finding in findings
    }

    return AuditSummary(
        total_findings=len(findings),
        supported_findings=supported_count,
        requires_verification=verification_count,
        unique_patterns=len(unique_patterns),
        rejected_elements=rejected_elements_count,
        rejected_matches=rejected_matches_count
    )

def create_audit_report(
    raw_findings,
    rejected_elements_count,
    rejected_matches_count,
    input_type="text"
):

    findings = create_audit_findings(raw_findings)

    summary = create_audit_summary(
        findings,
        rejected_elements_count,
        rejected_matches_count
    )

    report = AuditReport(
        report_id=str(uuid4()),
        created_at=datetime.now(timezone.utc).isoformat(),
        input_type=input_type,
        summary=summary,
        findings=findings
    )

    return report
