"""Provider Protocols and Pydantic v2 models for ASR, TTS, LLM, Vision, Speaker, OCR."""

from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, Field


class ASRHypothesis(BaseModel):
    """Single speech recognition hypothesis."""

    text: str
    confidence: float = Field(ge=0.0, le=1.0)


class TTSResult(BaseModel):
    """Synthesized audio reference and integrity hash."""

    audio_ref: str
    sha256: str


class VisionScoreResult(BaseModel):
    """Golden-sample similarity score."""

    score: float = Field(ge=0.0, le=1.0)
    matched_reference: str | None = None
    notes: str = ""


class DefectDetectionResult(BaseModel):
    """Detected manufacturing defects on a QA sample."""

    defect_count: int = Field(ge=0)
    defects: list[str] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0)


class SpeakerVerificationResult(BaseModel):
    """Speaker identity verification score."""

    score: float = Field(ge=0.0, le=1.0)
    verified: bool


class OCRExtractResult(BaseModel):
    """Structured fields extracted from a supplier bill or receipt."""

    fields: dict[str, Any]
    confidence: float = Field(ge=0.0, le=1.0)


@runtime_checkable
class ASRProvider(Protocol):
    def transcribe(self, audio_ref: str, language: str, context: str = "") -> list[ASRHypothesis]:
        """Transcribe an audio reference into ranked hypotheses."""


@runtime_checkable
class TTSProvider(Protocol):
    def synthesize(self, template_id: str, params: dict[str, Any], language: str) -> TTSResult:
        """Synthesize a localized audio clip from a template and params."""


@runtime_checkable
class LLMProvider(Protocol):
    def chat_json(self, system: str, user: str, json_schema: dict[str, Any]) -> dict[str, Any]:
        """Run structured JSON generation adhering to json_schema."""


@runtime_checkable
class VisionProvider(Protocol):
    def golden_sample_score(self, image_ref: str, reference_set: list[str]) -> VisionScoreResult:
        """Compare a QA image against golden reference images."""

    def detect_defects(self, image_ref: str) -> DefectDetectionResult:
        """Detect visible stitching/print defects on a QA sample."""


@runtime_checkable
class SpeakerProvider(Protocol):
    def verify(self, audio_ref: str, member_id: str) -> SpeakerVerificationResult:
        """Verify whether an audio clip matches the enrolled member voiceprint."""


@runtime_checkable
class OCRProvider(Protocol):
    def extract_bill(self, image_ref: str) -> OCRExtractResult:
        """Extract vendor, items, and paise total from a receipt photo."""
