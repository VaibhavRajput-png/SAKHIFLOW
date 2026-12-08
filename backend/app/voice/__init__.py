"""Voice and ML provider interfaces, fakes, HTTP clients, registry, and number grammar."""

from app.voice.numbers import NumberParse, parse_numbers
from app.voice.protocols import (
    ASRHypothesis,
    ASRProvider,
    DefectDetectionResult,
    LLMProvider,
    OCRExtractResult,
    OCRProvider,
    SpeakerProvider,
    SpeakerVerificationResult,
    TTSProvider,
    TTSResult,
    VisionProvider,
    VisionScoreResult,
)
from app.voice.registry import ProviderRegistry, get_provider_registry

__all__ = [
    "ASRHypothesis",
    "ASRProvider",
    "DefectDetectionResult",
    "LLMProvider",
    "NumberParse",
    "OCRExtractResult",
    "OCRProvider",
    "ProviderRegistry",
    "SpeakerProvider",
    "SpeakerVerificationResult",
    "TTSProvider",
    "TTSResult",
    "VisionProvider",
    "VisionScoreResult",
    "get_provider_registry",
    "parse_numbers",
]
