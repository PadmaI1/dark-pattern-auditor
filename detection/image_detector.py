from typing import Literal

from pydantic import BaseModel, Field, field_validator

from detection.detector import SuspiciousElement

from dotenv import load_dotenv
from langchain_google_genai import ChatGoogleGenerativeAI

from model_settings import IMAGE_DETECTION
from model_reliability import CHAT_TIMEOUT, ReliableChat
from langchain_core.messages import HumanMessage

from exceptions import AuditError
from image_processing.loader import load_images


class ImageSuspiciousElement(SuspiciousElement):

    evidence: str = Field(
        description=(
            "For textual evidence, copy the exact visible text. "
            "For visual evidence, describe the observable "
            "appearance, layout or state of the interface. "
            "Do not include assumptions or inferred behaviour."
        )
    )

    evidence_type: Literal[
        "textual",
        "visual"
    ] = Field(
        description=(
            "Whether the evidence is visible text "
            "or an observation about visual appearance."
        )
    )

    source_screen: int = Field(
        ge=1,
        description=(
            "The screenshot number from which "
            "the evidence was extracted."
        )
    )


class ScreenObservation(BaseModel):
    evidence: str
    evidence_type: Literal["textual", "visual"]

    @field_validator("evidence")
    @classmethod
    def check_length(cls, value):
        value = value.strip()
        if not 1 <= len(value) <= 240:
            raise ValueError("A supporting observation must contain 1 to 240 characters.")
        return value


class ScreenContext(BaseModel):
    source_screen: int = Field(strict=True, ge=1)
    observations: list[ScreenObservation] = Field(min_length=1, max_length=8)


class ImageDetectionResult(BaseModel):
    elements: list[ImageSuspiciousElement] = Field(
        description=(
            "Potentially suspicious elements "
            "identified in the screenshots."
        )
    )
    screen_context: list[ScreenContext] = Field(
        default_factory=list,
        max_length=5,
        description="Visible facts by screenshot, including ordinary details useful for comparison.",
    )

load_dotenv()

llm = ChatGoogleGenerativeAI(**IMAGE_DETECTION, max_retries=1, timeout=CHAT_TIMEOUT)

structured_llm = ReliableChat(llm, ImageDetectionResult, "image_detection")


def build_image_message(prompt, image_paths):

    if not isinstance(image_paths, list):

        raise AuditError(
            stage="image_validation",
            message="Image paths must be provided as a list."
        )

    if not 1 <= len(image_paths) <= 5:

        raise AuditError(
            stage="image_validation",
            message="Provide between 1 and 5 screenshots."
        )

    content = [
        {
            "type": "text",
            "text": prompt
        }
    ]

    for screen_number, image_data_url in enumerate(load_images(image_paths), start=1):

        content.append({
            "type": "text",
            "text": f"Screenshot {screen_number}:"
        })

        content.append({
            "type": "image_url",
            "image_url": {
                "url": image_data_url
            }
        })

    return HumanMessage(content=content)

