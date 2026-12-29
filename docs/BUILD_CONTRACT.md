# MPK Property Desk — Build Contract

This file is the source of truth for module boundaries, interfaces and conventions
for everyone (human or AI) working on this repository. Read it fully before
writing code. The application is a **local-first web app** for a real-estate
business in Pune, Maharashtra: WhatsApp + phone-call communication comes in,
AI extracts property/requirement data, data engineering cleans it, and the owner
gets a clean dashboard, inbox, matchmaking and a guarded "Ask your data"
(Text-to-SQL) screen.

---

## 1. Environment

| Item | Value |
|---|---|
| Repo root | `C:\Users\PC\Documents\deepseek-harness\MPK_Business_Agent` |
| Python venv | `<repo>\.venv\Scripts\python.exe` (Python 3.10) |
| Backend | FastAPI + SQLAlchemy 2 (sync sessions) + Pydantic v2 |
| Frontend | React 18 + TypeScript + Vite 6 (`frontend/`) |
| Database | PostgreSQL 17 *or* SQLite (dev/demo). Default: SQLite at `data/mpk.sqlite3`. |
| Run backend | `cd backend && ..\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8787` |
| Tests | `cd backend && ..\.venv\Scripts\python.exe -m pytest -q` |
| Build frontend | `cd frontend && npm run build` → `frontend/dist` served by FastAPI |

Set `PYTHONPATH=<repo>\backend` when running Python from the repo root.
For tests always use an isolated database, e.g.
`MPK_DATABASE_URL=sqlite:///C:/temp/test.sqlite3` and `MPK_SEED_DEMO_DATA=false`.
Never write to `data/mpk.sqlite3` from tests; never run a second uvicorn on port 8787.

The machine has a stale user-level `SSL_CERT_FILE`; pip needs `PIP_CERT` pointing at
a valid cert bundle. Runtime HTTP clients use `httpx` with its own certifi, so the
app is unaffected.

---

## 2. Conventions

- **Money** is always integer **rupees** (`price_inr`, budgets). Never floats.
- **Area** is always canonical float **sq. ft.** in `area_sqft`. Keep the original
  number/unit in `area_input_value` / `area_input_unit`.
- **Phones** are E.164 (`+9198...`). Normalisation lives in `services/nlp`.
- **Timestamps** are timezone-aware UTC in the DB; helpers in `app/utils/time.py`.
- **IDs** are integers. Properties get a display `code` (`MPK-P-00042`) assigned after flush.
- **Money/location enums** are plain strings from `app/models/enums.py`. Do not add PG enums.
- Use `AppError` subclasses from `app/errors.py` for expected failures; the app
  converts them to `{"error": {"code", "message", "details"}}`.
- List endpoints return `Page[T]` from `app/schemas/common.py` using
  `app.utils.crud.paginate/paginate_sort`. Query params are page/page_size.
- Every write of business data should go through `services/catalog.py` and record
  audit entries via `app.services.audit.record_audit` where practical.
- Keep pytest tests network-free; mock provider calls. Optional keys must not be
  required for the app to boot or for tests to pass.
- Python: type hints everywhere, `from __future__ import annotations`, docstrings
  for modules/classes, no dead code. Formatting: 100 cols, 4 spaces.
- Frontend: TypeScript strict, no `any` unless unavoidable, functional components,
  all server calls through `src/lib/api.ts`, design tokens in `src/styles`.
- Do not edit files outside your ownership scope. Shared files you must NOT edit:
  `app/main.py`, `app/db.py`, `app/config.py`, `app/errors.py`, `app/deps.py`,
  `app/models/**`, `app/schemas/**`, `app/utils/**`, `app/services/settings_store.py`,
  `app/services/catalog.py`, `app/api/__init__.py`, `frontend/src/App.tsx`,
  `frontend/src/lib/api.ts`, `frontend/src/components/ui/**`.
  If something is genuinely missing, work around it or report it in your final
  message instead of editing the file.

---

## 3. Architecture map

```
backend/app/
  main.py              app factory, static SPA serving, error handlers      [lead]
  config.py            infra settings (paths, DB url, port)                 [lead]
  db.py                engine/session/init_db, read-only session            [lead]
  deps.py              DbSession, Paging, LocalOnly                         [lead]
  errors.py            AppError hierarchy                                   [lead]
  models/              22 SQLAlchemy tables                                 [lead]
  schemas/             Pydantic HTTP contract                               [lead]
  utils/               text/crud/time/jsonable helpers                      [lead]
  services/
    settings_store.py  encrypted runtime settings + integration status      [lead]
    bootstrap.py       localities + demo seed bootstrap                     [lead]
    catalog.py         property/requirement/contact CRUD + normalisation    [lead]
    audit.py           audit trail helper                                   [lead]
    ai/                LLM/STT/TTS providers and registry                   [agent A]
    nlp/               phone/price/area/locality/language normalisation     [agent A]
    extraction/        prompts, LLM + heuristic extraction, apply pipeline  [agent A]
    replies.py         AI reply drafting (en/hi/mr)                         [agent A]
    messaging/         WhatsApp Cloud / Twilio / simulator adapters         [agent B]
    voice/             call lifecycle, recordings, TwiML                    [agent B]
    pipeline.py        inbound message/call orchestration                   [agent B]
    dedupe/            fingerprints, candidate search, merge                [agent C]
    integrity/         validation rules + review items                      [agent C]
    matching.py        buyer requirement × property scoring                 [agent C]
    quality.py         quality snapshot, scans, review queue, dashboard agg [agent C]
    textsql/           schema catalog, NL→SQL, guards, executor, write plan [agent D]
    importers.py       CSV + WhatsApp chat-export importers                [agent D]
  api/                 one module per feature area (see §6)                 [per owner]
  tests/               pytest suites                                        [everyone]
frontend/src/
  App.tsx, lib/api.ts, components/ui/**   shared shell + design system      [lead]
  pages/Dashboard.tsx, Settings.tsx, Simulator.tsx                          [agent E1]
  pages/Inbox.tsx, Properties.tsx, Requirements.tsx, Matches.tsx,
        Quality.tsx, Ask.tsx                                                [agent E2]
```

---

## 4. Cross-module interfaces (must match exactly)

### 4.1 Settings (`services/settings_store.py`)

```python
get_str(db, key, default="") -> str
get_bool / get_int / get_float / get_json
get_secret(db, key) -> str          # decrypted or env
set_value(db, key, value, is_secret=None)
public_settings(db) -> dict         # includes "_secrets" + "_integration_status"
integration_status(db) -> dict      # llm/stt/tts/whatsapp/voice readiness
business_name(db) -> str
```
Relevant keys: `llm_provider` (`auto|deepseek|openai_compatible|heuristic|disabled`),
`deepseek_api_key`, `deepseek_base_url`, `llm_model`, `elevenlabs_api_key`,
`stt_provider`, `tts_provider`, `elevenlabs_stt_model`, `elevenlabs_tts_model`,
`elevenlabs_voice_id`, `whatsapp_provider`, `voice_provider`, `meta_access_token`,
`meta_phone_number_id`, `meta_verify_token`, `meta_app_secret`, `meta_api_version`,
`twilio_account_sid`, `twilio_auth_token`, `twilio_whatsapp_from`, `twilio_voice_from`,
`reply_languages`, `default_language`, `auto_detect_language`, `ai_confidence_threshold`,
`dedupe_review_threshold`, `dedupe_auto_merge_threshold`, `match_min_score`,
`price_sanity_pct`, `enable_ai_replies`, `require_reply_approval`, `public_base_url`,
`business_name`, `owner_name`, `business_city`, `call_greeting_en|hi|mr`.

### 4.2 AI providers (`app/services/ai/`) — owner A

```python
# base.py
class LLMResult(BaseModel): text: str; provider: str; model: str; latency_ms: int
class Transcript(BaseModel): text: str; language: str | None; provider: str; duration_ms: int
class AudioResult(BaseModel): data: bytes; mime: str; provider: str

class LLMProvider(Protocol):
    name: str
    model: str
    def complete(self, *, system: str, user: str, temperature: float = 0.1,
                 max_tokens: int = 2000, json_mode: bool = False) -> LLMResult: ...

class STTProvider(Protocol):
    name: str
    def transcribe(self, path: Path, *, language: str | None = None) -> Transcript: ...

class TTSProvider(Protocol):
    name: str
    def synthesize(self, text: str, *, language: str = "en",
                   voice_id: str | None = None) -> AudioResult: ...

# registry.py
get_llm(db) -> LLMProvider | None          # None => heuristic mode
get_stt(db) -> STTProvider | None
get_tts(db) -> TTSProvider | None
llm_available(db) -> bool
test_provider(db, kind: Literal["llm","stt","tts"]) -> dict  # {ok, provider, message, latency_ms, sample}
```
Providers: `deepseek.py` (OpenAI-compatible `/chat/completions`, JSON mode, retries,
records `AiUsage`), `openai_compatible.py` (Ollama/vLLM base URL), `elevenlabs.py`
(Scribe STT + TTS), `local.py` (faster-whisper / IndicTTS placeholders raising
`IntegrationNotConfigured` with install hints), `heuristic.py` is not an LLM.
`get_llm` returns `None` when no key is configured or provider is `heuristic`.

### 4.3 NLP (`app/services/nlp/`) — owner A

```python
normalize_phone(raw: str | None) -> str | None            # E.164, +91 default
detect_language(text: str | None) -> str                  # "en" | "hi" | "mr" | "unknown"
parse_price_inr(text: str | None) -> int | None            # "1.25 Cr", "85 lakh", "75,00,000", "₹२.५ कोटी"
parse_area_sqft(value: float | None, unit: str | None) -> float | None
extract_area_mention(text: str) -> tuple[float | None, str | None]
convert_area(value: float, unit: str) -> float | None      # guntha/acre/hectare/sqm/sqyd
normalize_locality(db, raw: str | None) -> tuple[str | None, int | None, float]  # name, id, confidence
normalize_property_type(text: str | None) -> str | None
normalize_transaction_type(text: str | None) -> str | None
extract_price_fields(text: str) -> dict                     # price_inr/deposit_inr/maintenance_inr/rent_inr
clean_message_text(text: str) -> str
```

### 4.4 Extraction (`app/services/extraction/`) — owner A

```python
class ExtractionOutcome(BaseModel):
    payload: ExtractionPayload         # app/schemas/extraction.py
    provider: str
    model: str | None = None
    raw_output: str | None = None
    error: str | None = None

extract_message(db, *, text: str, contact_name: str | None = None,
                language: str | None = None) -> ExtractionOutcome
# Uses DeepSeek (or configured LLM) when available, otherwise the deterministic
# heuristic extractor. Never raises on bad model output: falls back and sets
# payload.confidence accordingly. Persists nothing (pipeline does).

apply_extraction(db, *, outcome: ExtractionOutcome, contact: Contact,
                 message: Message | None = None, call: Call | None = None,
                 ) -> ApplyOutcome
# Creates/updates property or requirement through services.catalog, runs dedupe
# (services.dedupe) and integrity (services.integrity), creates ReviewItems,
# runs matching (services.matching), writes an Extraction audit row.
class ApplyOutcome(BaseModel):
    property_id: int | None = None
    requirement_id: int | None = None
    review_item_ids: list[int] = []
    duplicates: list[dict] = []
    warnings: list[str] = []
```

### 4.5 Catalog (`services/catalog.py`) — owner: lead (already written)

```python
upsert_contact(db, *, phone: str | None, name: str | None = None,
               channel: str | None = None, whatsapp_id: str | None = None,
               roles: list[str] | None = None) -> tuple[Contact, bool]   # (contact, created)
create_property(db, data: dict, *, source_channel=None, source_contact_id=None,
                source_message_id=None, actor="owner", confidence=None) -> Property
update_property(db, prop: Property, data: dict, *, actor="owner") -> Property
create_requirement(db, data: dict, *, source_channel=None, source_contact_id=None,
                   source_message_id=None, confidence=None) -> Requirement
update_requirement(db, req, data: dict) -> Requirement
normalise_property_payload(db, data: dict) -> dict     # prices/areas/locality/pincode/ppsf
normalise_requirement_payload(db, data: dict) -> dict
property_payload_from_extraction(db, extracted: ExtractedProperty) -> dict
requirement_payload_from_extraction(db, extracted: ExtractedRequirement) -> dict
compute_quality_score(kind: str, data: dict) -> float   # kind: property|requirement|contact
```
Catalog commits nothing; it flushes and lets callers use `db.commit()` via the
request dependency or `session_scope()`.

### 4.6 Messaging / pipeline — owner B

```python
# services/messaging/base.py
class InboundTextEvent / InboundAudioEvent / InboundCallEvent (pydantic models)
class OutboundResult: ok: bool; external_id: str | None; error: str | None
class MessagingProvider(Protocol):
    name: str
    def configured(self, db) -> bool: ...
    def send_text(self, db, to_number: str, text: str) -> OutboundResult: ...
    def send_audio(self, db, to_number: str, path: Path) -> OutboundResult: ...
    def download_media(self, db, ref: str) -> bytes | None: ...

# services/messaging/registry.py
get_whatsapp_provider(db) -> MessagingProvider   # meta | twilio | simulator (never None)
get_voice_provider(db) -> dict   # {name, configured, label}

# services/pipeline.py
handle_inbound_text(db, payload: IngestTextPayload) -> IngestResponse
handle_inbound_audio(db, payload: IngestAudioPayload) -> IngestResponse
handle_inbound_call(db, payload: IngestCallPayload) -> IngestResponse
handle_call_recording(db, call: Call, recording_path: str) -> IngestResponse
```
Pipeline order: contact → conversation → message → (STT) → extraction → apply →
reply draft (if enabled) → audit. Return ids in `IngestResponse`. See
`app/schemas/ingest.py`.

WhatsApp Cloud specifics (owner B): GET verification (`hub.mode`, `hub.verify_token`,
`hub.challenge`), POST events for messages text/audio/image/document/location,
statuses, and calls (`field == "calls"` with connect/terminate events), media
download via Graph API, `X-Hub-Signature-256` HMAC validation with `meta_app_secret`.
Outbound text uses `POST /{phone_number_id}/messages`. All provider failures must be
logged and surfaced as `OutboundResult(ok=False, error=...)`, never crash the webhook.
Twilio: inbound WhatsApp form-encoded webhook, voice webhook returning TwiML
(`<Response><Say>...</Say><Record .../></Response>`), status/recording callbacks,
signature validation with `twilio_auth_token`.

### 4.7 Dedupe / integrity / matching / quality — owner C

```python
# services/dedupe/__init__.py
fingerprint_property(prop) -> str
find_property_duplicates(db, prop, *, threshold: float | None = None,
                         limit: int = 5) -> list[tuple[Property, float, list[str]]]
find_contact_duplicates(db, contact, threshold=0.85) -> list[tuple[Contact, float, list[str]]]
merge_properties(db, master_id: int, merge_ids: list[int], *, field_choices=None,
                 actor="owner", score=None, reason=None) -> MergeRecord
merge_contacts(db, master_id: int, merge_ids: list[int], *, actor="owner") -> MergeRecord

# services/integrity/__init__.py
class Finding(BaseModel): rule: str; severity: str; field: str | None; message: str
check_property(db, prop) -> list[Finding]
check_requirement(db, req) -> list[Finding]
check_contact(db, contact) -> list[Finding]
record_findings(db, entity_type, entity_id, findings, *, actor="system") -> list[ReviewItem]

# services/matching.py
score_pair(db, prop, req) -> tuple[float, list[dict]]   # 0..100 + human reasons
match_requirement(db, req, *, limit=8, min_score=None) -> list[Match]
match_property(db, prop, *, limit=8) -> list[Match]
refresh_matches(db, *, limit=500) -> dict   # {"created": n, "updated": n}

# services/quality.py
snapshot(db) -> QualitySnapshot
overview(db) -> QualityOverview
run_scan(db, *, auto_merge=False, limit=500, triggered_by="manual") -> QualityScanResult
resolve_review(db, item_id, *, action, note=None, resolution=None) -> ReviewItem
build_dashboard(db) -> DashboardSummary   # used by GET /dashboard/summary
```

### 4.8 Text-to-SQL / importers — owner D

```python
# services/textsql/engine.py
ask(db, question: str, *, max_rows: int = 200) -> AskResponse
# read path only: schema catalog + few-shot prompt -> sqlglot validation ->
# single SELECT, allow-listed tables/columns, forced LIMIT, read-only session,
# 8s statement timeout, audit row in sql_query_log. If no LLM key, fall back to
# a rules-based question parser for common intents (counts/top localities/latest)
# and clearly mark the answer as heuristic.
preview_write(db, question: str) -> WritePlanPreview   # validated plan, no changes
apply_write(db, preview_id: int) -> WriteApplyResult    # parameterised, audited
history(db, page, page_size) -> Page[SqlQueryLogRead]
schema_catalog(db) -> SchemaCatalogResponse
save_query / list_saved / delete_saved
```
Never let generated SQL execute against anything but the allow-listed read tables
(`properties`, `requirements`, `contacts`, `matches`, `calls`, `conversations`,
`messages`, `localities`, `tasks`, `review_items`). Never allow INSERT/UPDATE/DELETE/
DDL in `ask()`. Write intents must be previewed and explicitly confirmed.

### 4.9 Messaging provider test (used by settings) — owner B

```python
# services/messaging/registry.py
test_provider(db) -> dict  # {ok, provider, message, latency_ms}
```

---

## 5. HTTP surface (all under `/api`)

Response models are in `app/schemas/`. `*` = owner differs.

| Method & path | Response | Owner |
|---|---|---|
| GET `/health` | HealthResponse | lead |
| GET `/dashboard/summary` | DashboardSummary | C |
| GET/POST `/tasks`, PATCH/DELETE `/tasks/{id}` | Page[TaskRead] / TaskRead | lead |
| GET/POST `/contacts`, GET/PATCH/DELETE `/contacts/{id}` | Page[ContactListItem] / ContactRead | lead |
| POST `/contacts/merge` | MergeResult | C |
| GET `/contacts/{id}/timeline` | list[ActivityItem] | lead |
| GET/POST `/properties`, GET/PATCH/DELETE `/properties/{id}` | Page[PropertyListItem] / PropertyRead | lead |
| GET `/properties/{id}` | PropertyDetail | lead |
| POST `/properties/{id}/verify` | PropertyRead | lead |
| GET `/properties/{id}/media` | list[PropertyMediaRead] (ordered: cover first) | C |
| POST `/properties/{id}/media` | PropertyMediaRead (single photo/PDF upload; optional `caption` form field) | C |
| POST `/properties/{id}/media/bulk` | PropertyMediaBulkResult (multipart `files`; per-file errors) | C |
| PATCH `/properties/{id}/media/{media_id}` | PropertyMediaRead (`caption`, `is_cover`) | C |
| DELETE `/properties/{id}/media/{media_id}` | OkResponse (gallery copy only; Inbox original kept) | C |
| POST `/properties/{id}/media/from-message` | PropertyMediaBulkResult (`message_ids` from the Inbox) | C |
| GET `/media/inbox` | list[InboxMediaRead] (unassigned inbound photos/PDFs; `limit`, `contact_id`) | C |
| GET `/properties/{id}/matches` | list[MatchRead] | C |
| GET `/properties/{id}/duplicates` | list[DuplicateCandidate] | C |
| POST `/properties/merge` | MergeResult | C |
| GET `/properties/export?format=csv` | text/csv | lead |
| GET/POST `/requirements`, GET/PATCH/DELETE `/requirements/{id}` | Page[RequirementRead] / RequirementRead | lead |
| GET `/requirements/{id}/matches` | list[MatchRead] | C |
| POST `/requirements/{id}/refresh-matches` | list[MatchRead] | C |
| GET `/matches?status=&min_score=`, PATCH `/matches/{id}` | Page[MatchRead] / MatchRead | C |
| POST `/matches/{id}/share` | MatchRead | C |
| GET `/inbox/stats` | InboxStats | B |
| GET `/inbox/conversations`, GET `/inbox/conversations/{id}` | Page[ConversationListItem] / ConversationDetail | B |
| PATCH `/inbox/conversations/{id}`, POST `/inbox/conversations/{id}/read` | ConversationRead / OkResponse | B |
| POST `/inbox/conversations/{id}/messages` | MessageRead | B |
| POST `/inbox/messages/{id}/extract` | ExtractionResult | B |
| POST `/inbox/messages/{id}/transcribe` | TranscribeResponse | B |
| POST `/inbox/messages/{id}/reply` | ReplyDraftRead | B |
| GET `/inbox/drafts`, PATCH `/inbox/drafts/{id}` | list[ReplyDraftRead] / ReplyDraftRead | B |
| POST `/inbox/drafts/{id}/approve`, POST `/inbox/drafts/{id}/discard` | MessageRead / OkResponse | B |
| POST `/inbox/upload` | MediaUploadResponse | lead |
| GET `/calls`, GET `/calls/{id}`, POST `/calls` | Page[CallRead] / CallRead | B |
| PATCH `/calls/{id}`, POST `/calls/{id}/summarize`, POST `/calls/{id}/transcribe` | CallRead / TranscribeResponse | B |
| POST `/calls/initiate` | CallRead | B |
| GET `/quality/overview` | QualityOverview | C |
| GET `/quality/reviews`, POST `/quality/reviews/{id}/resolve` | Page[ReviewItemRead] / ReviewItemRead | C |
| POST `/quality/scan`, GET `/quality/runs`, GET `/quality/duplicates` | QualityScanResult / Page[DataQualityRunRead] / list[DuplicateGroup] | C |
| POST `/ask`, POST `/ask/write-preview`, POST `/ask/write-confirm` | AskResponse / WritePlanPreview / WriteApplyResult | D |
| GET `/ask/history`, GET `/ask/schema`, GET `/ask/examples` | Page[SqlQueryLogRead] / SchemaCatalogResponse / list[dict] | D |
| GET/POST `/ask/saved`, DELETE `/ask/saved/{id}` | SavedQueryRead | D |
| GET `/settings`, PUT `/settings` | SettingsResponse | D |
| POST `/settings/test` | ProviderTestResult | D |
| GET `/settings/system`, POST `/settings/backup` | SystemInfo / BackupResult | D |
| GET/POST `/settings/localities`, PATCH/DELETE `/settings/localities/{id}` | LocalityRead | D |
| POST `/simulator/message`, POST `/simulator/photo`, POST `/simulator/audio`, POST `/simulator/call` | IngestResponse / extended result / TranscribeResponse | B |
| POST `/public/enquiry` | WebsiteEnquiryResponse (public website form: honeypot + per-IP rate limit, no data returned) | lead |
| GET `/simulator/samples` | list[dict] | B |
| POST `/simulator/reset` | OkResponse | B |
| GET/POST `/webhooks/whatsapp`, POST `/webhooks/whatsapp/calls` | challenge / WebhookAck | B |
| POST `/webhooks/twilio/voice`, `/webhooks/twilio/voice/recording`, `/webhooks/twilio/status`, `/webhooks/twilio/whatsapp` | TwiML / OkResponse / WebhookAck | B |
| GET `/imports/kinds`, POST `/imports/csv`, POST `/imports/whatsapp-export` | ImportKindInfo[] / ImportSummary | D |
| GET `/imports/history`, GET `/imports/template/{kind}` | Page[ImportBatchRead] / CSV | D |

Frontend dev proxy: `/api` → `http://127.0.0.1:8787`. Production: FastAPI serves
`frontend/dist` and the SPA fallback, so all calls are same-origin.

---

## 6. Data engineering behaviour (what "clean data" means here)

1. **Normalise** on write: phone → E.164, price text → rupees, area → sqft (keeping
   the original), locality → canonical gazetteer name + pincode, property type /
   transaction type vocabulary, strip chat noise.
2. **Deduplicate** properties by blocking (locality/type/transaction) then scoring:
   reference/survey/CTS exact match, price within 12%, area within 15%, address and
   title similarity, same source contact. ≥ auto-merge threshold → merge (if enabled);
   ≥ review threshold → `ReviewItem(kind=duplicate_property)`; else distinct.
3. **Validate** every property/requirement/contact: required fields, price per sqft vs
   locality benchmark (warn on >30% deviation), impossible values, pincode/locality
   conflicts, RERA format, conflicting duplicates. Findings become review items.
4. **Match** buyer requirements to listings with an explainable 0–100 score:
   transaction intent, locality (weighted), budget, BHK, area, type, furnishing,
   urgency/freshness. Store top matches with human-readable reasons.
5. **Score** completeness/validity/uniqueness/freshness → overall 0–100 quality score.
6. Everything uncertain goes to the **review queue** rather than silently writing.
7. All merges/edits are audited (`audit_log`, `merge_records`).

---

## 7. Definition of done for each module

- Imports cleanly from a fresh process (`python -c "import app.main"`).
- Routes registered with correct paths, response models and status codes.
- No network calls at import time; optional keys degrade gracefully.
- Tests in `backend/tests/test_<area>.py` pass with `MPK_DATABASE_URL` pointing to a
  temp SQLite DB, `MPK_SEED_DEMO_DATA=false`.
- Handles empty DB and missing optional data without 500s.
- Final message: list of files created/changed, endpoint list, interface deviations,
  known limitations, and anything the integrator must know.
