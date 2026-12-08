"""Provider registry selecting fake or http per provider from settings."""

from dataclasses import dataclass

from app.core.config import Settings, get_settings
from app.voice.fakes import (
    FakeASRProvider,
    FakeLLMProvider,
    FakeOCRProvider,
    FakeSpeakerProvider,
    FakeTTSProvider,
    FakeVisionProvider,
)
from app.voice.http_clients import (
    HttpASRProvider,
    HttpLLMProvider,
    HttpOCRProvider,
    HttpSpeakerProvider,
    HttpTTSProvider,
    HttpVisionProvider,
)
from app.voice.protocols import (
    ASRProvider,
    LLMProvider,
    OCRProvider,
    SpeakerProvider,
    TTSProvider,
    VisionProvider,
)


@dataclass(frozen=True)
class ProviderRegistry:
    """Resolved ML providers and their active modes."""

    asr: ASRProvider
    tts: TTSProvider
    llm: LLMProvider
    vision: VisionProvider
    speaker: SpeakerProvider
    ocr: OCRProvider
    modes: dict[str, str]


def get_provider_registry(settings: Settings | None = None) -> ProviderRegistry:
    """Build provider instances according to MOCK_MODE and per-provider env vars."""
    cfg = settings or get_settings()
    base_url = cfg.gpu_worker_url

    asr_mode = cfg.effective_provider_mode(cfg.asr_provider)
    tts_mode = cfg.effective_provider_mode(cfg.tts_provider)
    llm_mode = cfg.effective_provider_mode(cfg.llm_provider)
    vision_mode = cfg.effective_provider_mode(cfg.vision_provider)
    speaker_mode = cfg.effective_provider_mode(cfg.speaker_provider)
    ocr_mode = cfg.effective_provider_mode(cfg.ocr_provider)

    return ProviderRegistry(
        asr=FakeASRProvider() if asr_mode == "fake" else HttpASRProvider(base_url),
        tts=FakeTTSProvider() if tts_mode == "fake" else HttpTTSProvider(base_url),
        llm=FakeLLMProvider() if llm_mode == "fake" else HttpLLMProvider(base_url),
        vision=FakeVisionProvider() if vision_mode == "fake" else HttpVisionProvider(base_url),
        speaker=FakeSpeakerProvider() if speaker_mode == "fake" else HttpSpeakerProvider(base_url),
        ocr=FakeOCRProvider() if ocr_mode == "fake" else HttpOCRProvider(base_url),
        modes={
            "asr": asr_mode,
            "tts": tts_mode,
            "llm": llm_mode,
            "vision": vision_mode,
            "speaker": speaker_mode,
            "ocr": ocr_mode,
        },
    )
