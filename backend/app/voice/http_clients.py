"""HTTP client provider implementations calling self-hosted GPU_WORKER_URL."""

from typing import Any

import httpx

from app.voice.protocols import (
    ASRHypothesis,
    DefectDetectionResult,
    OCRExtractResult,
    SpeakerVerificationResult,
    TTSResult,
    VisionScoreResult,
)


class HttpASRProvider:
    """Calls POST {GPU_WORKER_URL}/asr/transcribe."""

    def __init__(self, base_url: str, timeout: float = 30.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def transcribe(self, audio_ref: str, language: str, context: str = "") -> list[ASRHypothesis]:
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(
                f"{self.base_url}/asr/transcribe",
                data={"audio_ref": audio_ref, "language": language, "context": context},
            )
            resp.raise_for_status()
            payload = resp.json()
            return [ASRHypothesis(**item) for item in payload.get("hypotheses", [])]


class HttpTTSProvider:
    """Calls POST {GPU_WORKER_URL}/tts/synthesize."""

    def __init__(self, base_url: str, timeout: float = 30.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def synthesize(self, template_id: str, params: dict[str, Any], language: str) -> TTSResult:
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(
                f"{self.base_url}/tts/synthesize",
                json={"template_id": template_id, "params": params, "language": language},
            )
            resp.raise_for_status()
            return TTSResult(**resp.json())


class HttpLLMProvider:
    """Calls POST {GPU_WORKER_URL}/llm/chat_json (Ollama passthrough)."""

    def __init__(self, base_url: str, timeout: float = 60.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def chat_json(self, system: str, user: str, json_schema: dict[str, Any]) -> dict[str, Any]:
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(
                f"{self.base_url}/llm/chat_json",
                json={"system": system, "user": user, "json_schema": json_schema},
            )
            resp.raise_for_status()
            return dict(resp.json())


class HttpVisionProvider:
    """Calls POST {GPU_WORKER_URL}/vision/golden-score and /vision/detect."""

    def __init__(self, base_url: str, timeout: float = 30.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def golden_sample_score(self, image_ref: str, reference_set: list[str]) -> VisionScoreResult:
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(
                f"{self.base_url}/vision/golden-score",
                json={"image_ref": image_ref, "reference_set": reference_set},
            )
            resp.raise_for_status()
            return VisionScoreResult(**resp.json())

    def detect_defects(self, image_ref: str) -> DefectDetectionResult:
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(
                f"{self.base_url}/vision/detect",
                json={"image_ref": image_ref},
            )
            resp.raise_for_status()
            return DefectDetectionResult(**resp.json())


class HttpSpeakerProvider:
    """Calls POST {GPU_WORKER_URL}/speaker/verify."""

    def __init__(self, base_url: str, timeout: float = 30.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def verify(self, audio_ref: str, member_id: str) -> SpeakerVerificationResult:
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(
                f"{self.base_url}/speaker/verify",
                json={"audio_ref": audio_ref, "member_id": member_id},
            )
            resp.raise_for_status()
            return SpeakerVerificationResult(**resp.json())


class HttpOCRProvider:
    """Calls POST {GPU_WORKER_URL}/ocr/extract-bill."""

    def __init__(self, base_url: str, timeout: float = 30.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def extract_bill(self, image_ref: str) -> OCRExtractResult:
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(
                f"{self.base_url}/ocr/extract-bill",
                json={"image_ref": image_ref},
            )
            resp.raise_for_status()
            return OCRExtractResult(**resp.json())
