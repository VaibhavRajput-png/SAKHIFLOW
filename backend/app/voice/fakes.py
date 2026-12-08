"""Deterministic Fake provider implementations backed by fixtures/*.json."""

import hashlib
import json
from pathlib import Path
from typing import Any

from app.voice.protocols import (
    ASRHypothesis,
    DefectDetectionResult,
    OCRExtractResult,
    SpeakerVerificationResult,
    TTSResult,
    VisionScoreResult,
)

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


def _load_fixture(name: str) -> dict[str, Any]:
    path = FIXTURES_DIR / name
    return json.loads(path.read_text(encoding="utf-8"))


class FakeASRProvider:
    """Fixture-backed ASR provider."""

    def transcribe(self, audio_ref: str, language: str, context: str = "") -> list[ASRHypothesis]:
        data = _load_fixture("asr_fixtures.json")
        entries = data.get(audio_ref) or data["default"]
        return [ASRHypothesis(**item) for item in entries]


class FakeTTSProvider:
    """Fixture-backed deterministic TTS provider."""

    def synthesize(self, template_id: str, params: dict[str, Any], language: str) -> TTSResult:
        data = _load_fixture("tts_fixtures.json")
        prefix = data["default"]["audio_ref_prefix"]
        canonical = json.dumps(
            {"template_id": template_id, "params": params, "language": language},
            sort_keys=True,
        )
        digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        return TTSResult(
            audio_ref=f"{prefix}/{language}/{template_id}/{digest[:12]}.wav",
            sha256=digest,
        )


class FakeLLMProvider:
    """Fixture-backed structured JSON LLM provider."""

    def chat_json(self, system: str, user: str, json_schema: dict[str, Any]) -> dict[str, Any]:
        data = _load_fixture("llm_fixtures.json")
        if "order" in user.lower() or "bag" in user.lower():
            return dict(data["order_draft"])
        return dict(data["default"])


class FakeVisionProvider:
    """Fixture-backed golden-sample and defect detection provider."""

    def golden_sample_score(self, image_ref: str, reference_set: list[str]) -> VisionScoreResult:
        data = _load_fixture("vision_fixtures.json")
        entry = data.get(image_ref) or data["golden_default"]
        return VisionScoreResult(
            score=entry["score"],
            matched_reference=entry.get("matched_reference")
            or (reference_set[0] if reference_set else None),
            notes=entry.get("notes", ""),
        )

    def detect_defects(self, image_ref: str) -> DefectDetectionResult:
        data = _load_fixture("vision_fixtures.json")
        entry = data.get(image_ref) or data["defect_default"]
        return DefectDetectionResult(
            defect_count=entry.get("defect_count", 0),
            defects=entry.get("defects", []),
            confidence=entry.get("confidence", 0.9),
        )


class FakeSpeakerProvider:
    """Fixture-backed speaker verification provider."""

    def verify(self, audio_ref: str, member_id: str) -> SpeakerVerificationResult:
        data = _load_fixture("speaker_fixtures.json")
        entry = data.get(audio_ref) or data["default"]
        return SpeakerVerificationResult(**entry)


class FakeOCRProvider:
    """Fixture-backed receipt OCR provider."""

    def extract_bill(self, image_ref: str) -> OCRExtractResult:
        data = _load_fixture("ocr_fixtures.json")
        entry = data.get(image_ref) or data["default"]
        return OCRExtractResult(**entry)
