"""Tests for Fake ML providers, registry MOCK_MODE, Hindi number grammar, and Kannada TODO."""

import pytest

from app.core.config import Settings
from app.voice import get_provider_registry, parse_numbers
from app.voice.http_clients import HttpASRProvider, HttpLLMProvider


def test_fake_providers_and_registry_mock_mode() -> None:
    """MOCK_MODE=true forces fake providers even when env sets http."""
    cfg = Settings(mock_mode=True, asr_provider="http", llm_provider="http")
    reg = get_provider_registry(cfg)
    assert all(mode == "fake" for mode in reg.modes.values())

    hyps = reg.asr.transcribe("audio://demo/progress_25.wav", "hi")
    assert len(hyps) == 2
    assert hyps[0].confidence > 0.9

    tts = reg.tts.synthesize("progress_confirm", {"quantity": 25}, "hi")
    assert tts.audio_ref.startswith("audio://fake-tts/hi/progress_confirm/")
    assert len(tts.sha256) == 64

    llm_out = reg.llm.chat_json("sys", "500 cotton bags order", {})
    assert llm_out["quantity"] == 500

    vis = reg.vision.golden_sample_score("images://qa/defective_bag.jpg", ["ref1"])
    assert vis.score < 0.8
    defects = reg.vision.detect_defects("images://qa/defective_bag.jpg")
    assert defects.defect_count == 2

    spk = reg.speaker.verify("audio://demo/progress_25.wav", "m1")
    assert spk.verified is True

    ocr = reg.ocr.extract_bill("images://bill/1.jpg")
    assert ocr.fields["amount_paise"] == 285000

    # When mock_mode=False, http providers are selected
    cfg_http = Settings(mock_mode=False, asr_provider="http", llm_provider="http")
    reg_http = get_provider_registry(cfg_http)
    assert isinstance(reg_http.asr, HttpASRProvider)
    assert isinstance(reg_http.llm, HttpLLMProvider)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("0", 0.0),
        ("42", 42.0),
        ("२५ bag", 25.0),
        ("aaj pachees bag bane", 25.0),
        ("chaalis", 40.0),
        ("pachhattar", 75.0),
        ("ninyanve", 99.0),
        ("sau", 100.0),
        ("do sau pachchees", 225.0),
        ("paanch sau", 500.0),
        ("ek hazaar", 1000.0),
        ("dedh", 1.5),
        ("dedh sau", 150.0),
        ("dhai", 2.5),
        ("dhai sau", 250.0),
        ("saadhe teen", 3.5),
        ("saadhe chaar sau", 450.0),
        ("sava sau", 125.0),
        ("paune sau", 75.0),
        ("पचास बैग", 50.0),
    ],
)
def test_hindi_number_grammar(text: str, expected: float) -> None:
    """Hindi number grammar parses 0-1000, dedh, dhai, saadhe, and Devanagari forms."""
    parses = parse_numbers(text, "hi")
    assert parses, f"Expected parse for {text!r}"
    assert parses[0].value == pytest.approx(expected)


@pytest.mark.skip(reason="TODO: Kannada number grammar not yet implemented")
def test_kannada_number_grammar_todo() -> None:
    """Failing-skipped test documenting pending Kannada number grammar implementation."""
    parses = parse_numbers("ippatthu bag", "kn")
    assert parses[0].value == 20.0
