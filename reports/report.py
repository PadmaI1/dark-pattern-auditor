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

