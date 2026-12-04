# Roadmap: Running the AI Locally (AI4Bharat and friends)

The app is built so every AI capability sits behind a small provider interface. Moving
from proprietary APIs to local models is a configuration change plus an adapter — not a
rewrite. This document explains the target architecture, concrete open models, hardware
and a phased plan with acceptance criteria.

## 1. Current provider abstraction

```
app/services/ai/
  base.py               LLMProvider, STTProvider, TTSProvider protocols (+ result models)
  deepseek.py           DeepSeek chat completions (OpenAI-compatible, JSON mode)
  openai_compatible.py  Ollama / vLLM / LM Studio / any OpenAI-compatible endpoint
  elevenlabs.py         Scribe STT + multilingual TTS
  local.py              faster-whisper, AI4Bharat IndicTTS/IndicConformer, local LLM adapters
  registry.py           selects a provider from Settings (auto / deepseek / openai_compatible /
                        heuristic / local / disabled) and records usage
```

Settings keys: `llm_provider`, `openai_compatible_base_url`, `openai_compatible_model`,
`stt_provider`, `tts_provider`, plus voice IDs. The extraction pipeline calls
`extract_message()` regardless of provider; Text-to-SQL calls the same LLM provider.
Heuristic (rules) extraction remains the always-available fallback.

## 2. Local LLM (extraction, replies, summaries, Text-to-SQL)

Options, in order of effort:

| Option | Model examples | Hardware | Notes |
|---|---|---|---|
| Ollama | `qwen2.5:7b-instruct`, `gemma3:4b`, `llama3.1:8b`, `deepseek-r1:7b` (distill) | 8 GB RAM (Q4) / 8 GB VRAM | Easiest: install Ollama, `ollama pull`, set base URL to `http://127.0.0.1:11434/v1` |
| vLLM | `Qwen/Qwen2.5-7B-Instruct-AWQ`, `deepseek-ai/DeepSeek-Coder-V2-Lite` | NVIDIA 12–24 GB | Best throughput/latency; OpenAI-compatible server |
| llama.cpp | GGUF quantised 7–14B | CPU or 8 GB VRAM | Good on CPU-only laptops |
| Indic-focused | Sarvam / Krutrim / Project Indus derivations | varies | Evaluate Marathi/Hindi quality; licences vary |

Guidance:

- **Extraction and reply drafting** are structured/short tasks: a 7–8B instruct model at
  Q4 quality is usually enough. JSON mode matters — prefer models with reliable JSON
  following (Qwen2.5, Llama 3.1, DeepSeek distills).
- **Text-to-SQL** benefits from a coding-tuned model: Qwen2.5-Coder-7B-Instruct is a
  strong small option; keep the sqlglot guardrails regardless of provider.
- A 4-bit 8B model needs ~6–7 GB RAM; expect 2–6 s per extraction on CPU and well under
  1 s on a mid-range GPU. Run the model server as a Windows service beside the app.

**Hardware recommendation for the owner's laptop/server:** if it has no NVIDIA GPU but
has 32 GB RAM, run Ollama with a 7–8B Q4 model for replies; keep DeepSeek for extraction
(quality) or accept slower CPU inference. A small on-prem desktop with an RTX 4060 Ti
16 GB (or better) comfortably serves LLM + STT/TTS.

## 3. Local STT

| Option | Languages | Notes |
|---|---|---|
| **faster-whisper** (`large-v3`, `distil-large-v3`) | hi, mr, en (99 total) | Best effort/quality ratio; CTranslate2 INT8; CPU ~4–10× realtime, GPU much faster |
| **AI4Bharat IndicWhisper / IndicWav2Vec / IndicConformer** | 11+ Indian languages incl. Marathi | Indic-tuned; Conformer supports streaming; check model cards for ONNX/TorchScript export |
| Whisper.cpp | hi/mr/en | CPU-friendly, simpler deployment |

Implementation path (`app/services/ai/local.py`): load the model once per process
(lazy singleton), preprocess audio with ffmpeg/`soundfile` to 16 kHz mono WAV, run VAD
to skip silence, return `Transcript(text, language, provider)`. Add optional
`requirements-local.txt` extras: `faster-whisper`, `soundfile`, `onnxruntime` (or
`torch` for AI4Bharat). Never download models at request time — pre-fetch into
`data/models/`.

Accuracy notes for Marathi: WhatsApp voice notes are noisy, code-switched and often
short; punctuation is not essential for extraction. Keep the original audio; store
transcript confidence and language; allow the owner to correct transcripts in the Inbox
(corrections become evaluation data).

## 4. Local TTS

| Option | Languages | Notes |
|---|---|---|
| **AI4Bharat IndicTTS** (FastPitch/HiFi-GAN per language) | 13 Indian languages | Natural Indic voices; one model per language; CPU-feasible |
| **Coqui XTTS-v2** | 17 languages (incl. hi) | Voice cloning from a short sample; heavier |
| **Piper** | hi, mr voices available | Very fast CPU inference, robotic-ish but reliable |
| **Bhashini (ULCA)** | Indic | Cloud API (free tier) — not fully local, but Indian-language specialised |

Implementation: `TTSProvider.synthesize()` returns MP3/OGG bytes; the reply-approval
flow sends the audio as a WhatsApp voice note when `send_audio=true`. Voice IDs map per
language via Settings; store generated audio under `data/media/outbound/`.

## 5. More local components

- **Transliteration / translation:** IndicTrans2 (en↔mr/hi) for normalising
  code-switched messages; AI4Bharat IndicXlit for Latin↔Devanagari transliteration.
  Useful before extraction when a broker writes "Hinjewadi" vs "हिंजवडी".
- **Language identification:** fastText-based (GlotLID / IndicLID) or the existing
  heuristic + LLM fallback.
- **OCR for property documents (7/12, sale deed scans):** PaddleOCR / docTR with
  Devanagari support, plus a layout model. Phase 3.
- **Embeddings / semantic search:** multilingual e5 or BGE-M3 for cross-lingual
  locality/amenity 3search; optional.

## 6. Phased migration plan

**Phase 1 — Local STT + TTS (privacy win, low risk)**
- Add `requirements-local.txt`, download faster-whisper `distil-large-v3` + one
  IndicTTS/Hindi voice, implement `local.py`.
- Set `stt_provider=local`, `tts_provider=local`; test on 50 real voice notes.
- Acceptance: WER on Marathi/Hindi samples ≤ 20% relative to Scribe on the same audio;
  voice-note round trip works offline; no outbound audio content leaves the laptop.

**Phase 2 — Local LLM for replies and summaries**
- Run Ollama/vLLM; set `llm_provider=openai_compatible`.
- Keep extraction on DeepSeek until the local model matches on the golden set
  (see §7); then switch extraction too, or use hybrid routing (local for short/simple
  messages, cloud for long or low-confidence ones).
- Acceptance: extraction F1 within 5 points of DeepSeek; reply drafts acceptable in
  en/hi/mr; p95 latency < 8 s on the target hardware.

**Phase 3 — Local Text-to-SQL + document OCR**
- Swap in a coding model; run the 100-question evaluation; keep guardrails.
- Add OCR + document classification; auto-fill RERA/survey details from uploaded PDFs.
- Acceptance: ≥ 85% execution accuracy on the evaluated questions; zero guardrail
  escapes in adversarial tests.

**Phase 4 — Fully offline mode**
- A single installer that bundles models and runs with no internet; the UI shows an
  "Offline AI" badge and the Settings provider test verifies each local component.
- Optional: nightly retraining of the rules extractor from corrected extractions.

## 7. Evaluation harness (build before switching)

1. Curate **200 real messages** (with consent) across en/hi/mr, brokers/buyers/sellers,
   voice-note transcripts, plus 40 adversarial cases (spam, forwarding, multiple
   properties in one message).
2. Annotate: intent, transaction type, property type, locality, area, price, BHK,
   budget, contact role, missing fields.
3. Metrics: field precision/recall/F1, exact-match for numeric fields after
   normalisation, intent accuracy, JSON-validity rate, latency, cost.
4. For SQL: 100 questions with reference results; measure execution accuracy and
   guardrail block rate.
5. Store results in `docs/eval/` and gate provider switches on the acceptance criteria
   above.

## 8. Cost/privacy trade-offs

| Component | Cloud now | Local later | Why |
|---|---|---|---|
| Extraction | DeepSeek (very cheap, strong) | 7–8B local | Structured output; low cost cloud makes this optional |
| Replies | DeepSeek | local | Short text; privacy of customer conversations |
| STT/TTS | ElevenLabs | faster-whisper + IndicTTS | Audio is sensitive and expensive at volume |
| Text-to-SQL | DeepSeek | Qwen2.5-Coder / vLLM | Needs strong SQL reasoning; guardrails matter more than model choice |
| Embeddings | — | BGE-M3 | Enables semantic search without data egress |

The app's health endpoint and Settings screen already report which provider is active
(`ai_mode`), and every AI call is logged to `ai_usage` so cost and latency can be
compared before and after migration.
