# SakhiFlow GPU Worker & Model Wiring Guide

SakhiFlow keeps every ML model behind a typed Python `Protocol` in `app/voice/protocols.py`, with:
- Deterministic fixture fakes (`app/voice/fakes.py`) active whenever `MOCK_MODE=true` (default).
- Self-hosted HTTP clients (`app/voice/http_clients.py`) calling `GPU_WORKER_URL` when `MOCK_MODE=false` and a provider is set to `http`.

## 1. Environment Variables

Set `MOCK_MODE=false` to enable selective or full `http` providers:

| Variable | Values | Default | Target Endpoint |
|---|---|---|---|
| `MOCK_MODE` | `true` / `false` | `true` | Forces all providers to `fake` when `true` |
| `GPU_WORKER_URL` | Base URL | `http://localhost:8090` | Self-hosted FastAPI/Ollama GPU worker |
| `ASR_PROVIDER` | `fake` / `http` | `fake` | `POST /asr/transcribe` |
| `TTS_PROVIDER` | `fake` / `http` | `fake` | `POST /tts/synthesize` |
| `LLM_PROVIDER` | `fake` / `http` | `fake` | `POST /llm/chat_json` |
| `VISION_PROVIDER` | `fake` / `http` | `fake` | `POST /vision/golden-score`, `POST /vision/detect` |
| `SPEAKER_PROVIDER` | `fake` / `http` | `fake` | `POST /speaker/verify` |
| `OCR_PROVIDER` | `fake` / `http` | `fake` | `POST /ocr/extract-bill` |

## 2. Model Weights Placement

Mount weights into the GPU worker container (outside this repository) at `/models`:

```text
/models/
  asr/indic-conformer-hi-kn/     # AI4Bharat IndicConformer / Whisper fine-tuned weights
  tts/indic-parler-tts/          # Indic TTS checkpoints + voice presets
  llm/ollama/                    # Ollama model blobs (e.g., qwen2.5:7b-instruct)
  vision/dinov2-qa/              # Golden-sample embedding & defect detector weights
  speaker/ecapa-tdnn/            # Speaker verification embeddings
  ocr/paddleocr-indic/           # Receipt / supplier bill OCR weights
```

## 3. GPU Worker HTTP Contract

### `POST /asr/transcribe`
- **Request**: `multipart/form-data` (or form fields)
  - `audio_ref` (string, URI or uploaded file field `file`)
  - `language` (`"hi"` | `"kn"` | `"en"`)
  - `context` (optional string hint, e.g., `"bag count"`)
- **Response (`200 OK`)**:
```json
{
  "hypotheses": [
    {"text": "aaj pachees bag taiyar kiye", "confidence": 0.96},
    {"text": "aaj 25 bag taiyar kiye", "confidence": 0.91}
  ]
}
```

### `POST /tts/synthesize`
- **Request (`application/json`)**:
```json
{
  "template_id": "payout_statement",
  "params": {"amount_rupees": 1500},
  "language": "hi"
}
```
- **Response (`200 OK`)**:
```json
{
  "audio_ref": "audio://worker/tts/hi/payout_statement/9ab12c.wav",
  "sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
}
```

### `POST /llm/chat_json` (Ollama Passthrough)
- **Request (`application/json`)**:
```json
{
  "system": "Extract an SHG production order draft into JSON.",
  "user": "Need 500 cotton tote bags at Rs 50 piece rate in 10 days",
  "json_schema": {"type": "object", "properties": {"title": {"type": "string"}}}
}
```
- **Response (`200 OK`)**: JSON object strictly conforming to `json_schema`. Note: LLM outputs are **never** written directly to the ledger; they return proposal objects for human/API confirmation.

### `POST /vision/golden-score`
- **Request (`application/json`)**:
```json
{
  "image_ref": "images://qa/sample_01.jpg",
  "reference_set": ["ref://golden/cotton_bag_v1.jpg"]
}
```
- **Response (`200 OK`)**:
```json
{
  "score": 0.93,
  "matched_reference": "ref://golden/cotton_bag_v1.jpg",
  "notes": "Stitch alignment matches golden sample."
}
```

### `POST /vision/detect`
- **Request (`application/json`)**:
```json
{
  "image_ref": "images://qa/sample_01.jpg"
}
```
- **Response (`200 OK`)**:
```json
{
  "defect_count": 2,
  "defects": ["loose_seam", "uneven_hem"],
  "confidence": 0.89
}
```

### `POST /speaker/verify` & `POST /ocr/extract-bill`
- `POST /speaker/verify`: `{"audio_ref": "...", "member_id": "..."}` -> `{"score": 0.91, "verified": true}`
- `POST /ocr/extract-bill`: `{"image_ref": "..."}` -> `{"fields": {"vendor": "...", "category": "materials", "amount_paise": 285000}, "confidence": 0.92}`
