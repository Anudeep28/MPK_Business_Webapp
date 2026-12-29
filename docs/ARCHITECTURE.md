# Architecture

## 1. Goals and constraints

- **Single-user, local-first**: one Windows laptop owns the data. The UI is served by
  the app itself at `127.0.0.1`; no cloud dependency for the core workflow.
- **Messaging-first**: WhatsApp text/voice notes and phone calls are the primary input;
  the model must tolerate Hinglish, Marathi, abbreviations and photos.
- **Clean data as the product**: raw messages are preserved, but the business owner
  works with normalised, deduplicated, validated records and a review queue.
- **Safe AI**: every AI output is schema-validated and reversible; uncertain results go
  to a human. Text-to-SQL cannot write in read mode; writes require confirmation.
- **Provider-agnostic**: DeepSeek/ElevenLabs today, AI4Bharat/local models tomorrow,
  behind the same interfaces.

Non-goals for this iteration: multi-tenant SaaS, mobile apps, property-portal
publishing, e-signature/document-vault workflows, real-time agent collaboration.

## 2. Logical architecture

```
                 ┌────────────────────────────────────────────────────────────┐
   WhatsApp  ───► │  FastAPI app (127.0.0.1:8787)                              │
   Meta/Twilio    │                                                            │
   webhooks       │  api/  ── HTTP contract (Pydantic schemas)                 │
   (via tunnel)   │    │                                                       │
                 │    ├─ inbox/simulator/webhooks → services/pipeline ─────┐   │
                 │    │                                                   │   │
                 │    ├─ properties/requirements/contacts ──► catalog ────┤   │
                 │    │                                                   ▼   │
   React SPA ◄───┼──── dashboard/quality/matches ◄── quality/dedupe/matching │   │
   (static)      │    │                                                       │   │
                 │    ├─ ask (Text-to-SQL) ──► textsql/llm + sqlglot guards │   │
                 │    ├─ settings (encrypted keys)                          │   │
                 │    └─ imports (CSV / WhatsApp export)                     │   │
                 │                                                          │   │
                 │  services/  ── npm? no ── business logic                │   │
                 │    ai/ nlp/ extraction/ messaging/ voice/ dedupe/        │   │
                 │    integrity/ matching/ quality/ textsql/ catalog/        │   │
                 │    settings_store/ bootstrap/ audit                       │   │
                 │                                                          ▼   │
                 │  SQLAlchemy 2 (sync) ──► PostgreSQL 17 / SQLite        │   │
                 └────────────────────────────────────────────────────────────┘
                        │                                   │
                        ▼                                   ▼
             AI providers (DeepSeek,          data/ (media, logs, backups,
             ElevenLabs, local adapters)      encrypted secret key)
```

The SPA is built by Vite into `frontend/dist` and mounted by FastAPI; in development the
Vite dev server proxies `/api` and `/media` to the backend, so both modes share one
HTTP contract.

## 3. Inbound message lifecycle

1. **Transport**: Meta Cloud API or Twilio posts to `/api/webhooks/...`; the test console
   calls the same pipeline directly with `provider="simulator"`.
2. **Verification + idempotency**: webhook signature checked when secrets are configured;
   raw payload stored in `webhook_events` keyed by a deterministic event key; duplicate
   deliveries are ignored.
3. **Persistence**: contact upsert (E.164 phone), conversation lookup/create, inbound
   `message` row (text or media path), conversation preview/unread counters.
4. **Media**: WhatsApp media downloaded via Graph API and stored under `data/media/inbound/`
   and linked to the message (path, MIME, original name, size); voice notes are
   transcribed (ElevenLabs Scribe or local STT) with language detection. Inbound
   photos/PDFs are auto-saved to the property created/updated by a recent property offer
   from the same conversation (seller/broker flow): the bytes are copied into
   `data/media/properties/<id>/` and a `property_media` row records the source message,
   contact and whether it was auto-attached. Buyer photos stay unassigned in the Inbox
   until the owner chooses **Save to property**. `property_media` is the single gallery
   store (cover, caption, order, SHA-256 dedupe); deleting a gallery item never removes
   the Inbox original. The legacy `properties.photos` JSON is read-only fallback.
5. **Extraction**: LLM call with a JSON-schema prompt and one repair retry, validated by
   `ExtractionPayload`; on any failure fall back to the deterministic rules extractor.
   Result recorded in `extractions` (provider, model, prompt version, raw output).
6. **Application**: `extraction.apply` normalises fields through `catalog`, creates or
   updates the property/requirement, links the source message/contact, computes
   fingerprints and quality scores. General chat is classified but creates no business
   rows; contacts tagged `personal` are stored without AI processing; the opt-in
   business-keyword prefilter skips the LLM for messages with no property signals
   (existing sellers/buyers always bypass it).
7. **Data engineering**: duplicate candidates (`dedupe`), integrity findings
   (`integrity`), review items for anything uncertain; matches generated against
   requirements (`matching`); all writes audited.
8. **Reply**: a draft is generated only for business intents (property offer,
   requirement, or a confident business enquiry); general/personal chat never gets a
   draft. Drafts are queued in `reply_drafts` for owner approval (unless auto-send is
   explicitly enabled).
9. **Response**: the webhook returns quickly; the UI polls/refetches. Failures are
   isolated per stage so one bad message never blocks the rest.

Calls follow the same shape: Twilio voice webhook → TwiML greeting/recording → recording
callback → download + STT → extraction → call summary/next action.

## 4. Data model (22 tables)

| Domain | Tables | Purpose |
|---|---|---|
| People | `contacts`, `localities` | Buyers/sellers/brokers/tenants; Pune gazetteer with aliases, pincode and ₹/sqft bands |
| Inventory | `properties`, `property_media` | Listings: canonical sqft + original unit, price/ppsf, BHK, legal/land fields, provenance, dedupe/quality metadata. `property_media` = managed gallery (cover, caption, order, source message/contact, SHA-256, auto-attach flag); legacy JSON `properties.photos` kept as fallback |
| Demand | `requirements`, `matches` | Buyer requirements and explainable match scores/reasons with status |
| Conversation | `conversations`, `messages`, `reply_drafts` | Threads, message bodies/transcripts/media, AI drafts + approval state |
| Voice | `calls` | Provider ids, duration, recording, transcript, summary, outcome/next action |
| AI audit | `extractions`, `ai_usage` | Every extraction attempt (raw output, parsed payload, confidence) and provider usage/latency |
| Data quality | `review_items`, `merge_records`, `data_quality_runs` | Human review queue, immutable merge snapshots, scan history |
| Operations | `app_settings`, `audit_log`, `sql_query_log`, `saved_queries`, `webhook_events`, `import_batches`, `tasks` | Encrypted settings, change audit, Text-to-SQL history, saved reports, webhook idempotency, import runs, follow-ups |

Design choices:

- **Portable types**: JSONB variant on PostgreSQL, JSON on SQLite; prices as BIGINT
  rupees; areas as float sqft; enums as validated strings (no PG enum migrations).
- **Soft deletes** on properties/requirements/contacts (`deleted_at`) so references and
  history survive; duplicates are marked via `duplicate_of_id` / `merged_into_id`.
- **No ORM relationships** in the hot path — explicit joins keep N+1 out of list
  endpoints and make the Text-to-SQL schema simple.
- **Audit-first**: `audit_log` records before/after diffs for edits, merges, deletes and
  every gallery action (upload, auto-link, caption, cover, remove).
- **Additive upgrades**: `create_schema()` runs an idempotent column/index upgrade for
  later `property_media` fields, so an existing client database gains photo management
  without data loss or a separate migration tool.

## 5. Service boundaries

| Service | Responsibility | Notes |
|---|---|---|
| `catalog` | Single write path for entities: validation, canonicalisation, titles, fingerprints, quality score, audit | All callers (APIs, extraction, imports, Text-to-SQL writes) go through it |
| `ai` | Provider adapters + selection + usage logging | `get_llm()` returns `None` → rules mode; never raises at import |
| `nlp` | Phone, price, area, locality, language, type normalisation | Pure functions + gazetteer lookups; safe fallbacks in `catalog` |
| `extraction` | Intent classification, field extraction, apply | LLM → validated payload → rules fallback; application via catalog |
| `messaging` / `voice` | Provider adapters, webhook parsing, TwiML, media download | Simulator is a full provider, used by tests and the test console |
| `media_library` | Property photo gallery + inbound-media linking | Validated uploads, cover/caption/order/delete, SHA-256 dedupe, copy-with-provenance, auto-attach, Inbox unassigned queue, merge cover normalisation |
| `pipeline` | Orchestration of one inbound event/call | Idempotent, stage-level error isolation |
| `dedupe` | Fingerprints, blocking, scoring, merge | Merge unions fields by completeness, rewires references, snapshots |
| `integrity` | Rule engine → findings → review items | Locality price bands, required fields, coherence, legal formats |
| `matching` | Explainable 0–100 scores | Hard filters (intent/type/budget) + weighted soft criteria |
| `quality` | Snapshot, scans, dashboard aggregation | Computes completeness/validity/uniqueness/freshness |
| `textsql` | Schema catalogue, NL→SQL, guardrails, executor, write plans | sqlglot AST validation + read-only session + timeouts |
| `api/public` | Website lead form | Honeypot + per-IP rate limit; only public write endpoint besides webhooks |
| `settings_store` | Runtime settings, encrypted secrets, integration status | Env > DB > default resolution |
| `bootstrap` / `seed_data` | First-run gazetteer + demo workspace | Idempotent |

## 6. Text-to-SQL safety (defence in depth)

1. **Prompt** — schema catalogue with business descriptions, enum values, join hints and
   few-shot examples; strict output format.
2. **Parse** — `sqlglot` must parse exactly one statement.
3. **Policy** — SELECT/CTE only, allow-listed tables/views, no dangerous functions
   (`pg_sleep`, `set_config`, file/extension functions, `information_schema`,
   `pg_catalog`), no comments/stacked statements, forced `LIMIT` (max 2000).
4. **Execution** — dedicated read-only session: PostgreSQL `SET TRANSACTION READ ONLY` +
   `statement_timeout=8s`; optional dedicated `mpk_ro` role; SQLite `PRAGMA query_only`.
5. **Audit** — every question, SQL, status, row count and duration is stored in
   `sql_query_log`.
6. **Writes** — separate path: LLM returns a structured plan (allow-listed entities and
   columns), previewed with before/after values, persisted as a preview, then applied
   only after explicit confirmation through parameterised queries and catalog
   validation. Mass updates/deletes are rejected; previews expire.

## 7. Frontend

- React 18 + TypeScript + Vite, React Router, Recharts, Lucide.
- Custom design system (`styles/global.css` + `components/ui.tsx`): warm paper palette,
  deep-green brand, terracotta accent, light/dark themes, responsive layout, skeleton
  loaders, empty/error states, toasts, drawers, modals.
- Typed client (`lib/api.ts`) is the only server access point; pages own their state
  (no global store) and use `useAsync`/`useDebouncedValue` for fetching.
- Routes lazy-load; the FastAPI app serves the SPA with history fallback.

## 8. Configuration & secrets

- Infrastructure config (paths, DB URL, port) from `.env`/environment.
- Business + integration settings from the `app_settings` table, editable in the UI;
  secrets encrypted with Fernet using `data/.secret.key` (0600 best effort). Environment
  variables override database values (useful for IT-managed deployments).
- The settings endpoint never returns secret values, only masks/sources; provider test
  buttons make a minimal real call to confirm credentials.

## 9. Failure handling & degradation

| Failure | Behaviour |
|---|---|
| LLM key missing/invalid/rate-limited | Rules extractor; `ai_usage` records the error; UI shows rules mode |
| STT unavailable | Message stored with audio + note; transcript can be supplied manually |
| WhatsApp provider not configured | Simulator provider keeps the pipeline usable; outbound send returns a clear error |
| Duplicate/integrity service error | Logged; extraction still applies with a warning instead of failing the request |
| Ingestion stage failure | Isolated in `message.error` / `extraction.status`; webhook still acknowledges |
| Database down | Health endpoint reports it; UI shows connection error; server exits on startup failure |
| Text-to-SQL guardrail violation | Blocked with a friendly explanation and audit row; never executed |
| Bad model output | Schema validation → one repair retry → heuristic fallback → review item |

## 10. Deployment topology

```
Windows laptop
├── run.cmd → uvicorn (127.0.0.1:8787) → SPA + API
├── PostgreSQL 17 (localhost:5432/5433) or SQLite file
├── data/ (media, logs, backups, key)
└── optional cloudflared/ngrok tunnel → Meta / Twilio webhooks only
```

The app is a singleton: one process, one database, one owner. Horizontal scaling is not
required; if the business grows, the natural next step is a small office server with
PostgreSQL plus role-based multi-user authentication.

## 11. Testing strategy

- **Unit**: NLP parsers (price/area/phone/language/locality), dedupe scoring, integrity
  rules, matching, SQL guardrails.
- **Integration**: FastAPI `TestClient` against isolated SQLite (webhooks → pipeline →
  extraction → DB; settings masking; CRUD; Ask read/write paths; imports).
- **Seed**: demo dataset invariants (counts, foreign keys, review items, idempotency).
- **Manual**: Test console end-to-end with real provider keys; PostgreSQL smoke test;
  backup/restore; UI pass through every screen.
- **Future**: golden-set evaluation harness for extraction/STT/SQL described in
  `docs/ROADMAP_LOCAL_AI.md`.

## 12. Known limitations / next steps

- WhatsApp **Business Calling** is account-gated by Meta; real phone calls use Twilio.
- No multi-user auth/permissions; single owner account on a trusted laptop.
- `create_all()` schema management (no Alembic migrations yet) — fine for the current
  single-install lifecycle; migrations will be added before widespread upgrades.
- Matching is rule/score based, not learned; feedback loop (interested/rejected) can
  later train weights.
- No OCR of title documents yet.
- Media storage is local disk (no object storage/retention policy); implement retention
  for voice recordings once volume grows.
