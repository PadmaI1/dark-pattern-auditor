from typing import Literal
from pydantic import BaseModel, Field, model_validator

from dotenv import load_dotenv
from langchain_google_genai import ChatGoogleGenerativeAI

from model_settings import CLASSIFICATION
from model_reliability import CHAT_TIMEOUT, ReliableChat

load_dotenv()

llm = ChatGoogleGenerativeAI(**CLASSIFICATION, max_retries=1, timeout=CHAT_TIMEOUT)

class PatternMatch(BaseModel):
    pattern_id: str
    pattern_name: str
    clause: str

    reasoning: str = Field(
        description="Explain how the observed evidence relates to the legal definition."
    )

    confidence: Literal["high", "medium", "low"]

    evidence_status: Literal[
        "supported",
        "requires_verification"
    ] = Field(
        description="Whether the necessary factual conditions are supported by the available evidence."
    )

    missing_evidence: list[str] = Field(
        description="Additional information needed to establish whether the pattern applies."
    )

    @model_validator(mode="after")
    def check_confidence(self):

        if (
            self.evidence_status == "requires_verification"
            and self.confidence == "high"
        ):
            raise ValueError(
                "High confidence is not allowed when verification is required."
            )

        return self


class ClassificationResult(BaseModel):
    matches: list[PatternMatch] = Field(
        description="Legal dark pattern categories that may match the evidence."
    )


class ImagePatternMatch(PatternMatch):
    supporting_observation_ids: list[str] = Field(
        default_factory=list,
        max_length=6,
        description="IDs of supplied supporting observations used in the reasoning.",
    )


class ImageClassificationResult(ClassificationResult):
    matches: list[ImagePatternMatch]


structured_llm = ReliableChat(llm, ClassificationResult, "classification")
image_structured_llm = ReliableChat(llm, ImageClassificationResult, "classification")

def format_legal_context(documents):
    return "\n\n".join(
        f"Pattern ID: {document.metadata['pattern_id']}\n{document.page_content}"
        for document in documents
    )


