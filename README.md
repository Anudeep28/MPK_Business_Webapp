# MPK Property Desk

A **local-first web app** for a Pune real-estate business. It turns the daily flood
of WhatsApp messages, voice notes and phone calls into a clean, searchable property
database — and gives the owner matching buyers, a review queue for doubtful data, and
a plain-English "Ask your data" screen backed by guarded Text-to-SQL.

Everything runs on the business owner's own Windows laptop. No cloud account is
required to start: the app ships with a realistic demo workspace, a rules-based
extractor that works without any API key, and a test console that simulates WhatsApp
and phone calls end to end.

```
 WhatsApp / calls ──► ingest ──► AI extraction ──► normalise ──► dedupe & validate
                                                                      │
        dashboard ◄── clean data ◄── PostgreSQL ◄── matches ◄── review queue
             │
             └──► "Ask your data" (guarded Text-to-SQL) · CSV exports · follow-ups
```

## Screens

| Overview | Inbox |
|---|---|
| ![Overview](docs/screenshots/dashboard.png) | ![Inbox](docs/screenshots/inbox.png) |

| Properties | Data quality |
|---|---|
| ![Properties](docs/screenshots/properties.png) | ![Data quality](docs/screenshots/quality.png) |

| Ask your data (Text-to-SQL) | Test console |
|---|---|
| ![Ask your data](docs/screenshots/ask.png) | ![Test console](docs/screenshots/simulator.png) |

More: [requirements](docs/screenshots/requirements.png) ·
[matches](docs/screenshots/matches.png) ·
[follow-ups](docs/screenshots/tasks.png) ·
[imports](docs/screenshots/imports.png) ·
[settings](docs/screenshots/settings.png)

## What it does

| Area | Capability |
|---|---|
| **Communication** | WhatsApp Cloud API text/media in/out, Twilio WhatsApp + programmable voice, WhatsApp Business Calling webhooks, inbound/outbound call records with recordings + transcripts |
| **AI extraction** | DeepSeek (or any OpenAI-compatible LLM) extracts property, buyer requirement, contact and intent from English/Hindi/Marathi messages and call transcripts. Falls back to a built-in rules extractor when no key is configured |
| **Voice** | ElevenLabs Scribe speech-to-text and multilingual text-to-speech; local STT/TTS adapters documented for later |
| **Data engineering** | Canonical units (guntha/acre/sqm → sq ft), Indian price parsing (lakh/crore/Devanagari), Pune locality gazetteer with price bands, phone normalisation to E.164, duplicate detection + merge with audit trail, integrity rules, review queue, 0–100 quality score |
| **Property photos** | Managed gallery per listing: multi-photo upload + PDF brochures, cover image, captions, remove, SHA-256 dedupe, source/provenance. Inbound WhatsApp photos are stored on the message; seller/broker photos around a property offer are auto-saved to that property, buyer photos stay in Inbox until **Save to property**; `Add from Inbox` picks unassigned photos; list shows cover thumbnail + count |
| **Matching** | Explainable 0–100 buyer ↔ listing scores with reasons; match status workflow |
| **Text-to-SQL** | Schema-aware NL→SQL for reads with strict sqlglot guardrails + read-only execution; writes go through validated, previewed, confirmed plans |
| **Operations** | Conversation inbox with clearly labelled **Conversation list** / **Open conversation** panes, AI extraction cards, per-chat reply composer and a dedicated **AI reply drafts** drawer (customer name, edit, discard, approve & send), follow-up tasks, CSV exports, CSV + WhatsApp chat-export imports, encrypted API keys, automated backups |
| **Local AI roadmap** | Provider abstraction already supports local LLM/STT/TTS (AI4Bharat, faster-whisper, IndicTTS, Ollama/vLLM) — see [docs/ROADMAP_LOCAL_AI.md](docs/ROADMAP_LOCAL_AI.md) |

## Quick start (Windows laptop)

Prerequisites: **Python 3.10+** and **Node.js 18+** (for building the UI), plus
**PostgreSQL 14+** if you want the production database (SQLite works out of the box).

```powershell
# 1. one-time setup: python env, UI build, database, demo data
powershell -ExecutionPolicy Bypass -File setup.ps1

# 2. start the app (opens the browser)
.\run.cmd
```

Open <http://127.0.0.1:8787>. The first run seeds a demo workspace (45 listings,
buyers, brokers, conversations, calls and deliberate data-quality issues) so every
screen is populated. Use the **Test console** to send a sample WhatsApp message and
watch extraction, dedupe, matching and reply drafting happen in one click.

### Try it without any credentials

1. **Test console** → send "2 BHK flat for sale in Kothrud, 950 sqft, 85 lakh, semi
   furnished" as a new WhatsApp message.
2. Open **Inbox** → see the message, the extracted data card and the drafted reply;
   approve it (simulated send).
3. **Matches** → buyers whose requirements fit that listing.
4. **Data quality** → dedupe/integrity findings and the review queue.
5. **Ask your data** → "How many active listings in Kothrud?" … then "Show average
   price per sq ft by locality".

When you are ready for real data: close the app, delete `data/mpk.sqlite3` (or start
with an empty PostgreSQL database), set `MPK_SEED_DEMO_DATA=false` in `.env`, and start
again — see [docs/USER_GUIDE.md](docs/USER_GUIDE.md) §1.

### Connect the real world (optional, in Settings)

- **DeepSeek** — paste the API key in *Settings → AI & voice*. Richer extraction,
  summaries and reply drafting.
- **ElevenLabs** — key enables voice-note transcription (Scribe) and spoken replies.
- **WhatsApp Cloud API (Meta)** — phone number ID, WABA ID, access token, verify token
  and app secret; paste the webhook URL shown in Settings into your Meta app.
- **Twilio** — account SID, auth token, WhatsApp sender and voice number; point the
  voice/status webhooks at this app.
- For live webhooks the laptop needs a public HTTPS tunnel (cloudflared/ngrok); the
  UI stays on `127.0.0.1`. Details in [docs/INTEGRATIONS.md](docs/INTEGRATIONS.md).

## Repository layout

```
backend/                 FastAPI app
  app/
    models/              22 SQLAlchemy tables (properties, requirements, messages, calls, ...)
    schemas/             Pydantic HTTP contract
    services/
      ai/                DeepSeek / ElevenLabs / local provider adapters
      nlp/               Indian phone, price, area, locality, language normalisation
      extraction/        LLM + rules extraction, apply pipeline
      messaging/         WhatsApp Cloud, Twilio, simulator adapters
      voice/             call lifecycle, TwiML, recordings
      dedupe/            fingerprints, candidate search, merge
      integrity/         validation rules → review queue
      matching.py        explainable buyer ↔ listing scoring
      quality.py         quality scoring, scans, dashboard aggregation
      textsql/           schema catalogue, NL→SQL, guardrails, executor, write plans
      catalog.py         single write path for contacts/properties/requirements
      settings_store.py  encrypted runtime settings
    api/                 one router per feature area
  tests/                 pytest suites
frontend/                React 18 + TypeScript + Vite UI
  src/pages/             Overview, Inbox, Properties, Requirements, Matches,
                         Data quality, Ask your data, Test console, Settings, Imports
docs/                    architecture, user guide, deployment, integrations, local-AI roadmap
scripts/                 setup, database, dev and test helpers
data/                    created at runtime: SQLite DB, media, logs, backups, encryption key
setup.ps1 / run.ps1 / run.cmd
```

## Technology

- **Backend**: Python 3.10+, FastAPI, SQLAlchemy 2, Pydantic v2, psycopg 3, sqlglot.
- **Frontend**: React 18, TypeScript, Vite, Recharts, Lucide icons; custom warm
  design system (no UI framework build dependency).
- **Database**: PostgreSQL (production) or SQLite (zero-config demo/tests).
- **AI**: DeepSeek chat completions, ElevenLabs Scribe/TTS, pluggable local providers.

## Documentation

| Document | Contents |
|---|---|
| [docs/GO_LIVE_CHECKLIST.md](docs/GO_LIVE_CHECKLIST.md) | What is left to do, and what is required from the business owner (credentials, accounts, data) |
| [docs/SECURITY.md](docs/SECURITY.md) | Security model: key handling, webhook/tunnel exposure, what is protected and what is not |
| [docs/LICENSING.md](docs/LICENSING.md) | Licensing guidance for selling the app to a client |
| [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) | Licenses of bundled open-source dependencies |
| [docs/USER_GUIDE.md](docs/USER_GUIDE.md) | Day-to-day guide for the business owner, screen by screen |
| [docs/CLIENT_REQUIREMENTS.md](docs/CLIENT_REQUIREMENTS.md) | Client onboarding checklist: laptop, accounts and credentials, data and decisions needed to install and go live at their office |
| [docs/MPK_Client_Setup_Guide.docx](docs/MPK_Client_Setup_Guide.docx) · [PDF](docs/MPK_Client_Setup_Guide.pdf) | Client-facing step-by-step setup guide: Meta WhatsApp fields, DeepSeek/ElevenLabs accounts, business details, data import (fill-in tables) |
| [docs/CLIENT_SETUP_GUIDE.md](docs/CLIENT_SETUP_GUIDE.md) | Markdown source of the client setup guide |
| [docs/DEMO_GUIDE.md](docs/DEMO_GUIDE.md) | Architecture, feature walkthrough, 15-minute demo script and client Q&A |
| [docs/MPK_Property_Desk_Demo.pptx](docs/MPK_Property_Desk_Demo.pptx) | Client presentation deck (16 slides, speaker notes, app screenshots) |
| [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) | Install, PostgreSQL, auto-start, backups, updates, troubleshooting |
| [docs/INTEGRATIONS.md](docs/INTEGRATIONS.md) | DeepSeek, ElevenLabs, WhatsApp Cloud API, Twilio, webhook tunnelling |
| [docs/WEBSITE_FORM.md](docs/WEBSITE_FORM.md) | Public website enquiry form endpoint + HTML snippet |
| [docs/META_APP_PUBLISHING.md](docs/META_APP_PUBLISHING.md) | Meta app Development vs Live: when you must publish, and how |
| [docs/ROADMAP_LOCAL_AI.md](docs/ROADMAP_LOCAL_AI.md) | Moving STT/TTS/LLM/Text-to-SQL to AI4Bharat/local models |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Data flow, modules, data model, security, limitations |
| [docs/BUILD_CONTRACT.md](docs/BUILD_CONTRACT.md) | Engineering contract: interfaces, HTTP surface, conventions |

## Development

```powershell
# backend with reload + Vite dev server (http://localhost:5173)
powershell -ExecutionPolicy Bypass -File scripts\dev.ps1

# tests (isolated SQLite)
powershell -ExecutionPolicy Bypass -File scripts\test.ps1

# rebuild the UI
powershell -ExecutionPolicy Bypass -File scripts\build_ui.ps1
```

Admin CLI: `python -m app.cli init-db|seed|reset-demo --yes|stats|scan|backup`.

## Security & privacy

- Binds to `127.0.0.1` by default; remote API access requires an explicit token.
- API keys are encrypted at rest (Fernet, key in `data/.secret.key`) and never
  returned by the settings endpoint.
- Text-to-SQL reads execute in a read-only transaction with an 8s statement timeout,
  table/function allow-lists and forced `LIMIT`; writes require preview + confirmation
  and are audited. A dedicated PostgreSQL read-only role is supported.
- Customer data stays on the laptop unless you configure an AI provider or a public
  webhook tunnel — in which case only the message text needed for that operation is
  sent to the provider.

## Status

MVP+ implementation, verified end to end:

- **396 backend tests** (`pytest`) covering NLP, extraction, messaging/webhooks, pipeline,
  dedupe/merge, integrity, matching, quality, Text-to-SQL guardrails, imports, settings and
  the demo seed.
- **53-point end-to-end smoke suite** run against both **SQLite** and **PostgreSQL 17**
  (demo seed → dashboard → CRUD → merge → quality scan → inbox → simulator message/audio/call
  → settings → imports → Ask/Text-to-SQL incl. guardrail blocking).
- **Production UI build** (Vite) type-checks clean; every screen visually verified at
  1440px (see the screenshots above).
- A throwaway PostgreSQL instance was used for verification; the client's own PostgreSQL is
  configured by `scripts/setup_postgres.ps1` (creates `mpk_app` + read-only `mpk_ro`).

Live integration code paths (Meta WhatsApp Cloud API, Twilio WhatsApp/voice, DeepSeek,
ElevenLabs) are implemented and unit-tested with mocked transport, but require the owner's
credentials/account approval. WhatsApp Business Calling availability depends on Meta's
allow-listing for the account; ordinary calls are covered through Twilio voice.

## License

**Proprietary — All rights reserved.** This is a commercial product, not open source.
See [LICENSE](LICENSE) and the client-licensing guidance in
[docs/LICENSING.md](docs/LICENSING.md). Third-party components keep their own licenses
(see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)).

Keep this repository **private** while it contains commercial source code. The business
owner is responsible for their own Meta/WhatsApp, Twilio, DeepSeek and ElevenLabs accounts
and for complying with those platforms' terms.
