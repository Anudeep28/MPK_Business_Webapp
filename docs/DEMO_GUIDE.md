# MPK Property Desk — Architecture, Features & Demo Guide

Everything you need to understand the product and present it confidently in a client demo.
For a printable/visual version, open **`docs/MPK_Property_Desk_Demo.pptx`** alongside this guide.

> **One-line pitch:** *MPK Property Desk turns the flood of WhatsApp messages, voice notes and
> calls into a clean, trustworthy property database — automatically extracting listings and
> buyer requirements, removing duplicates, matching buyers to properties, and answering
> questions in plain English. It runs on the owner's own laptop, and nothing is sent to a
> customer without the owner's approval.*

---

## 1. The problem we solve

A Pune real-estate business receives property offers, buyer enquiries and broker messages all
day — as WhatsApp text, voice notes, phone calls, and website leads. Today that information
lives in chats and notebooks, gets duplicated by multiple brokers, and is impossible to search
or match reliably.

| Today (before) | With MPK Property Desk (after) |
|---|---|
| Enquiries scattered across WhatsApp, calls, website | **One Inbox** for every conversation, with transcript and AI summary |
| Listings typed again into Excel/notebooks | **Properties** created automatically from messages, normalised to Pune conventions |
| Same flat offered by 3 brokers as 3 different entries | **Duplicate detection + merge**, with audit trail |
| Missing price/area/locality; wrong pincode; bad RERA | **33 integrity rules**, review queue and a 0–100 quality score |
| Buyers and listings never matched systematically | **Explainable 0–100 matching** with reasons ("Within budget", "Locality match") |
| Owner can't answer "how many 2 BHKs in Kothrud?" quickly | **Ask your data** — plain-English questions → guarded SQL → table/chart |
| Personal chats mixed with business messages | **Business-intent gating**, **Mark as personal**, optional keyword pre-filter |
| Data locked in one phone/laptop with no history | **Local database, audit log, daily backups, encrypted keys** |

---

## 2. The 30-second pitch (say this first)

> "MPK Property Desk is an AI-powered operations desk built specifically for a Pune real-estate
> business. Every WhatsApp message, voice note, call and website enquiry lands in one Inbox.
> The AI understands English, Hindi and Marathi — including lakh/crore prices and guntha/acre
> land — and turns each real listing or buyer requirement into structured, cleaned data. It
> removes duplicates, flags missing or suspicious details, matches buyers with properties, and
> answers business questions in plain English. The business owner stays in control: every reply
> needs approval, personal chats are ignored, and the data stays on their own laptop."

---

## 3. Architecture — the whole picture

### 3.1 In one sentence

A **local-first web application**: a React web interface and a FastAPI backend run on the
owner's Windows laptop, store everything in PostgreSQL (or SQLite), use DeepSeek + ElevenLabs
for AI, and connect to WhatsApp/Twilio/website through a secured public webhook tunnel.

```mermaid
flowchart LR
    subgraph CH["1 · Channels (where messages come from)"]
        WA["WhatsApp Cloud API<br/>(text, voice notes, media)"]
        TW["Twilio Voice<br/>(phone calls + recordings)"]
        WF["Website form<br/>/api/public/enquiry"]
        SIM["Test Console<br/>+ CSV / WhatsApp imports"]
    end

    subgraph ING["2 · Ingestion & pipeline"]
        WH["Webhook gateway<br/>signature check · idempotency"]
        PIPE["Pipeline orchestrator<br/>contact → conversation → message<br/>media/transcript → extraction → applied → reply draft"]
    end

    subgraph AI["3 · AI layer (pluggable)"]
        DS["DeepSeek LLM<br/>extraction · replies · SQL"]
        EL["ElevenLabs<br/>STT (Scribe) · TTS"]
        RB["Rules fallback<br/>no key needed"]
        LOCAL["Local AI adapters<br/>faster-whisper · IndicTTS · Ollama"]
    end

    subgraph DE["4 · Data engineering"]
        NORM["Normalise<br/>₹ lakh/crore · guntha/acre→sqft<br/>E.164 phone · Pune locality+pincode"]
        DEDUPE["Dedupe & merge<br/>fingerprints + scoring"]
        INTEG["Integrity rules<br/>33 checks → review queue"]
        MATCH["Matching<br/>explainable 0–100"]
        QUAL["Quality score<br/>0–100"]
    end

    subgraph DATA["5 · Storage"]
        DB[("PostgreSQL 17 / SQLite<br/>22 tables")]
        MEDIA["Media files<br/>+ audit, query logs, backups"]
    end

    subgraph UX["6 · Experience (browser, localhost:8787)"]
        UI["Dashboard · Inbox · Properties · Requirements · Matches<br/>Data quality · Ask your data · Follow-ups · Imports · Settings"]
    end

    WA --> WH
    TW --> WH
    WF --> PIPE
    SIM --> PIPE
    WH --> PIPE
    PIPE --> AI
    AI --> DE
    DE --> DATA
    DATA --> UX
    UX -->|"owner actions, approvals, Ask"| DB
    UX -->|"outbound replies (approved)"| WA
    UX -->|"outbound calls"| TW
```

**Security band (applies everywhere):** localhost-only binding · tunnel exposes only
`/api/webhooks/*`, `/api/health` and `/api/public/enquiry` · signature-verified webhooks ·
encrypted/masked API keys · guarded read-only Text-to-SQL · human approval for outbound
messages · audit log. Details in [SECURITY.md](SECURITY.md).

### 3.2 Plain-English component map

| Layer | What it uses | What it does |
|---|---|---|
| **Experience** | React 18, TypeScript, Vite, Recharts, custom design system | 11 screens: Overview, Inbox, Properties, Requirements, Matches, Follow-ups, Data quality, Ask your data, Test console, Imports, Settings |
| **API** | FastAPI, Pydantic v2 | 84 API paths, validation, consistent error envelope, auto API docs at `/api/docs` |
| **Channels** | Meta WhatsApp Cloud API, Twilio (WhatsApp + voice), website form endpoint, simulator, CSV/WhatsApp exporters | Receive and send messages, download voice notes/recordings, call webhooks |
| **Ingestion pipeline** | `services/pipeline.py` | Turns an inbound event into a stored conversation/message, runs STT, extraction, data engineering, reply drafting — stage-isolated so one failure never drops a message |
| **AI layer** | DeepSeek (`deepseek-chat`), ElevenLabs (Scribe STT, multilingual TTS), rules extractor, adapters for Ollama/vLLM/faster-whisper/AI4Bharat | Extract structured property/requirement JSON, draft replies in en/hi/mr, summarise calls, generate SQL, transcribe audio |
| **Data engineering** | `catalog`, `dedupe`, `integrity`, `matching`, `quality` | Canonical values, duplicate detection + audited merge, 33 validation rules, explainable matches, quality scoring, review queue |
| **Text-to-SQL** | `services/textsql` + `sqlglot` | Natural-language questions → validated single `SELECT` → read-only execution → table/chart; writes only as previewed, confirmed plans |
| **Storage** | PostgreSQL 17 (production) or SQLite (zero-config demo/tests); 22 tables; media on disk | Single source of truth for contacts, listings, requirements, conversations, calls, extraction audit, reviews, tasks, settings, audit log |
| **Security** | Access-control middleware, HMAC signature checks, Fernet-encrypted settings, CSP/headers, read-only SQL role | Keeps customer data local, keys private, webhooks authentic, AI actions safe |

### 3.3 The technology stack

| Area | Choice | Why it fits this client |
|---|---|---|
| Backend | Python 3.10+, FastAPI, SQLAlchemy 2, Pydantic v2 | Fast to extend, great AI/Indian-language ecosystem, clean API |
| Database | PostgreSQL 17 (or SQLite for demo) | Client requested PostgreSQL; SQLite makes first-run and tests frictionless |
| Frontend | React 18 + TypeScript + Vite + Recharts | Fast local UI, no cloud hosting needed; custom warm design system |
| LLM | DeepSeek (OpenAI-compatible), local LLM adapter | Low cost, strong extraction/reasoning; can move on-prem later |
| Speech | ElevenLabs Scribe (STT) + multilingual TTS; local adapters | Understands Marathi/Hindi voice notes; local option on roadmap |
| Messaging | Meta WhatsApp Cloud API (primary), Twilio (WhatsApp fallback + voice calls) | Official WhatsApp channel; calls covered today via Twilio |
| Text-to-SQL safety | `sqlglot` AST validation + allow-lists + read-only role | Guardrails independent of the AI model |
| Testing | 412 pytest tests; 53-point smoke suite on SQLite + PostgreSQL 17 | Verifiable quality before every demo/delivery |

### 3.4 The journey of one message (tell this story in the demo)

1. **Receive** — A WhatsApp message/voice note arrives at the webhook (or a website enquiry hits
   the public form, or the owner uses the Test Console).
2. **Store & understand the channel** — Contact, conversation and message are saved; WhatsApp
   media is downloaded; voice notes are transcribed (ElevenLabs) and the language is detected.
3. **Extract** — DeepSeek returns strict JSON: intent (`property_offer` / `requirement` /
   `enquiry` / `general`), property/requirement fields, missing fields, confidence. If no AI
   key is configured or the model fails, a deterministic rules extractor takes over.
4. **Apply** — The extractor's output is validated and normalised: prices (`85 lakh`,
   `1.25 Cr`, `₹75,00,000`), areas (`guntha`, `acre`, `sqm` → sq ft with original unit kept),
   locality canonicalised against the Pune gazetteer (+ pincode), phone to `+91…`, title
   generated. A property or requirement record is created (or linked).
5. **Clean & verify** — Duplicate candidates are scored; integrity rules run (price vs locality
   benchmark, pincode mismatch, BHK/area coherence, RERA format, land survey number, missing
   fields). Anything uncertain goes to the **review queue** instead of being silently trusted.
6. **Match** — New requirements are scored against active listings (and vice versa); only
   plausible pairs are stored, each with human-readable reasons.
7. **Draft** — For business messages only, a reply is drafted in the customer's language and
   parked for the owner's approval. General/personal chat is stored but never drafted.
8. **Show** — The dashboard, inbox, inventory, quality screen and "Ask your data" all reflect
   the new data immediately. Every change is written to the audit log.

### 3.5 Data model in plain English

22 tables, grouped by purpose:

- **People & places** — `contacts` (buyers, sellers, brokers, tenants; roles, tags, languages,
  `personal` tag support), `localities` (80+ Pune areas with aliases, pincode, coordinates and
  ₹/sq ft price bands).
- **Inventory** — `properties` (sale/rent, type, locality, canonical `area_sqft` + original
  unit, price, ₹/sq ft, BHK, floor, furnishing, legal fields: RERA, survey/CTS, khata, land use,
  confidence, quality, duplicate pointer, provenance).
- **Demand** — `requirements` (buy/rent, budget range, localities, BHK, area, urgency,
  purpose, contact) and `matches` (score, reasons, status: suggested → shared → interested /
  rejected / visited).
- **Conversations** — `conversations`, `messages` (text, audio, image, document, location,
  call), `reply_drafts` (draft → approved/sent/discarded), `calls` (direction, duration,
  recording, transcript, summary, outcome).
- **AI & quality audit** — `extractions` (every extraction attempt + raw output + parsed JSON +
  confidence), `review_items` (human decision queue), `merge_records`, `data_quality_runs`,
  `ai_usage`.
- **Operations** — `tasks` (follow-ups), `app_settings` (encrypted keys + business config),
  `audit_log`, `sql_query_log`, `saved_queries`, `webhook_events` (idempotency), `import_batches`.

### 3.6 Deployment model

```
Windows laptop (owner's)
├─ run.cmd → FastAPI on http://127.0.0.1:8787 → serves the React UI + API
├─ PostgreSQL 17 (or SQLite file in data/)
├─ data/  media · logs · backups · .secret.key
├─ AI calls out over HTTPS: DeepSeek, ElevenLabs (only the message/audio needed)
└─ optional HTTPS tunnel (cloudflared) → Meta / Twilio webhooks / website form
```

- **One-time setup:** `setup.ps1` (venv, UI build, database, demo data).
- **Daily run:** `run.cmd` (one click; opens the browser).
- **PostgreSQL:** `scripts\setup_postgres.ps1` creates the app database + a read-only role for
  Text-to-SQL.
- **Public exposure:** only while a tunnel is running, and only webhook/health/website-form
  paths are reachable; every data endpoint returns 403 to non-local callers.
- **Local AI later:** same app; swap providers in Settings/`.env` to Ollama/vLLM, faster-whisper,
  AI4Bharat IndicTTS. See [ROADMAP_LOCAL_AI.md](ROADMAP_LOCAL_AI.md).

---

## 4. Key features (what to show and why it matters)

### 4.1 Unified Inbox — every conversation, understood

- WhatsApp text, voice notes, calls and website leads in one place; searchable by name, phone
  or message; unread/pending indicators.
- **AI extraction card** under each inbound message: intent, confidence, language, extracted
  fields, missing fields, created property/requirement link, warnings, **Re-extract**.
- **Reply drafting in the customer's language** (English/Hindi/Marathi) with **Approve / Edit /
  Discard**; nothing is sent automatically. The **N drafts to review** chip at the top opens
  the **AI reply drafts** drawer (each draft shows the customer's name); inside a chat, the
  **Reply** box offers *Review pending draft* for that conversation.
- **Contact 360** drawer: roles, linked properties/requirements, call history, owner notes, and
  **Mark as personal** (stops AI processing for friends/family).
- Calls and missed calls appear as records with transcripts/summaries and follow-up prompts.
- **Photos:** every inbound photo/PDF is stored with the conversation. Seller/broker photos
  sent around a property offer are auto-saved to that property; buyer photos wait in the Inbox
  until you click **Save to property**. The property drawer has a managed gallery (cover,
  captions, remove, **Add from Inbox**) and the list shows a cover thumbnail + photo count.

### 4.2 AI extraction built for Indian real estate

- **Languages:** English, Hindi, Marathi and Hinglish; Devanagari numerals (`१.२५ कोटी`).
- **Prices:** `85 lakh`, `1.25 Cr`, `₹75,00,000`, `35k rent`, deposits, maintenance.
- **Land units:** guntha, acre, hectare, sqm, gaj, bigha, cent → canonical sq ft (original unit
  preserved). Pune convention: 1 guntha = 1,089 sq ft.
- **Pune knowledge:** 80+ localities, aliases ("Hinjewadi/Hinjawadi", "KP"), pincodes, price
  bands; Marathi locality names map to canonical English names.
- **Legal fields:** RERA ID, 7/12 survey number, CTS, khata, land use, title-clear notes.
- **Never invents:** missing fields stay empty and are flagged; low confidence goes to the
  review queue. Intent gating means general chat creates no records.
- **Always works:** with no AI key or during an outage, a rules extractor keeps the pipeline
  running; the UI marks it clearly.

### 4.3 Data engineering — from messages to trustworthy records

- **Normalise on write:** phone → E.164, price → rupees, area → sq ft, locality + pincode,
  vocabulary (flat/plot/shop, sale/rent, furnishing, availability).
- **Deduplicate:** fingerprints + blocking + weighted scoring (references, price within 12%,
  area within 15%, title/address similarity, same source, pincode) → review or auto-merge
  (off by default). Merge fills missing fields, moves links, keeps a snapshot and audit rows.
- **Validate:** 33 rules across properties (19), requirements (10), contacts (4): missing
  values, price outside locality ₹/sq ft band, rent-vs-sale confusion, pincode mismatch,
  impossible floors, BHK/area coherence, land/RERA checks, budget inversion, past possession,
  invalid phone, duplicate phone.
- **Review queue:** everything uncertain becomes a decision for the owner, not silent data.
- **Quality score:** 96/100 in the demo workspace (completeness 99, validity 92, uniqueness 92,
  freshness 100) with drill-down and scan history.

### 4.4 Buyer–listing matching — explainable, not a black box

- Hard guards: same intent (buy↔sale, rent↔rent), budget ceiling (excludes >125% over budget),
  property type, locality overlap (with pincode fallback).
- Weighted score: budget fit (25), locality (25), type (10), BHK (15), area (10),
  furnishing/parking/floor (5), freshness/urgency (10).
- Every match shows **reasons** with points ("Within budget — ₹85,00,000 fits the ₹90,00,000
  budget", "Locality match", "3 BHK as requested").
- Workflow: Suggested → Shared → Interested / Rejected / Visited. One-click refresh, and new
  messages trigger matching automatically.

### 4.5 Ask your data — guarded Text-to-SQL

- Ask in plain English: counts, averages, top-N, budgets, calls, reviews, matches, "cheapest
  3 BHK in Baner", etc. Shows the **SQL it ran**, results table, auto chart, row count, timing,
  and a CSV download.
- **Read mode is locked down:** exactly one `SELECT`/CTE, allow-listed tables/columns only,
  forbidden dangerous functions/schemas, mandatory `LIMIT`, read-only database session (and an
  optional dedicated read-only PostgreSQL role), 8-second timeout, every question logged.
- **Change-data mode:** the AI returns a structured plan (insert/update/delete) → the owner
  sees current vs proposed values → confirms → parameterised apply → audit log. Mass edits are
  refused; previews expire.
- **No AI key?** Rules-based answers cover ~20 common business questions and are labelled as
  such. Saved queries keep regular reports one click away.

### 4.6 Operations cockpit

- **Overview:** 7 KPIs (active listings, new requirements, match suggestions, open reviews,
  messages today, AI processed today, quality), "Needs your attention" with 6 action groups,
  7-day listings/messages charts, status donut, top localities, quality snapshot, recent
  activity, top matches.
- **Follow-ups:** tasks with due dates/priority, overdue highlighting, linked to contacts.
- **Imports:** properties/contacts/requirements CSV (flexible headers, Indian price/area
  parsing, row-level errors) and WhatsApp chat-export `.txt` (≤300 messages per file).
- **Exports:** filtered properties CSV; Ask results CSV.
- **Website form:** public `POST /api/public/enquiry` (honeypot, 5/IP/10 min, toggle in
  Settings) → website conversation + contact tags → normal pipeline.
- **Settings:** business profile/languages; AI providers with **Test** buttons; WhatsApp/Twilio
  credentials + webhook URLs; reply approval and prefilter switches; quality thresholds;
  locality dictionary; backup; system info.
- **Backups:** one click (SQLite copy or `pg_dump`), 14-day rolling script for Task Scheduler.

### 4.7 Trust, privacy and safety

- **Local-first:** data lives on the owner's laptop; the UI is localhost-only. Only the tunnel's
  webhook + website-form endpoints are public.
- **Keys:** encrypted at rest when entered in Settings (Fernet), masked in every API response,
  never delivered to the browser; environment overrides for IT-managed deployments.
- **Tunnel protection:** non-local requests to any data endpoint return 403; webhooks are
  HMAC-verified (Meta `X-Hub-Signature-256`, Twilio signature) and refuse unsigned public
  traffic; delivery is de-duplicated.
- **Human in the loop:** replies need approval; uncertain extractions go to review; duplicate
  auto-merge is off by default.
- **Personal-chat controls:** business-intent gating; **Mark as personal**; optional keyword
  pre-filter that skips the LLM for obvious chit-chat (existing sellers/buyers bypass it).
- **Audit:** edits, merges, reviews, AI extractions and SQL questions are logged.
- **Hardening:** CSP, frame-deny, content-type nosniff, upload size/path limits, parameterised
  queries everywhere.

### 4.8 Extensible, future-proof AI

DeepSeek and ElevenLabs are wired today, but every AI capability sits behind a provider
interface: `llm_provider`, `stt_provider`, `tts_provider` can point to DeepSeek/ElevenLabs,
OpenAI-compatible servers (Ollama/vLLM) or local engines (faster-whisper, AI4Bharat
IndicConformer/IndicTTS). The roadmap in [ROADMAP_LOCAL_AI.md](ROADMAP_LOCAL_AI.md) covers
moving STT/TTS/LLM on-device for full privacy.

### 4.9 What's in the demo dataset (45 listings · 24 requirements · 18 contacts)

- 27 flats, 7 plots/land, 7 commercial, 4 villa/rowhouse/bungalow across 26 Pune localities.
- 14 buy + 10 rent requirements; 10 WhatsApp conversations (English/Hindi/Marathi; 42 messages
  including 2 voice notes and 1 document), 6 calls, 4 matches (scores 95.9–98.6), 3 open follow-ups.
- **Deliberately imperfect data** so the quality features have something to show: 4 duplicate
  groups (Kothrud pair, Kharadi triple, Viman Nagar pair, Baner office pair), 11 integrity
  issues (missing price/area/locality, pincode mismatch, price outlier, malformed RERA,
  3 BHK in 380 sq ft, rent listing with ₹1.25 Cr price, land missing survey).
- Quality score **96/100**; **18 open review items**; 5 duplicate reviews, 11 integrity, 2
  low-confidence extractions. **3 AI reply drafts await approval.**

---

## 5. Live demo script (15 minutes)

**Setup before you start:** app running at `http://127.0.0.1:8787`, demo data pristine (see §7),
browser zoom 100%, full-screen. Open the **Test Console** in a second tab so you can switch
quickly.

| Time | Screen | What you do | What you say / what they see |
|---|---|---|---|
| **0:00–1:30** | **Overview** | Open the app; point at the 7 KPIs, "Needs your attention" (63 items across 6 groups), charts and quality 96/100 | "This is the owner's morning view. 42 live listings, 14 new buyer requirements, 18 reviews waiting, quality 96/100. Everything that needs a decision is surfaced here." |
| **1:30–4:00** | **Inbox** | Open **Sunita Patil** (Marathi, seller/landlord): show the message, extraction card (2 BHK Kothrud, 1,010 sq ft, ₹1.55 Cr, confidence), pending AI draft in Marathi, click **Approve** (or explain the button), then the contact drawer and **Mark as personal** | "Every channel lands here. The AI understood Marathi, pulled out the property details and drafted a reply in Marathi. Nothing goes out until the owner approves. Friends can be marked personal so the AI never touches their messages." |
| **4:00–6:30** | **Test Console** | Tab 2: **WhatsApp message** → click a sample or paste: *"3 BHK flat for sale in Baner, 1450 sqft, 1.85 Cr, 7th floor, semi furnished, RERA registered"* → **Send message**. Show result: DeepSeek intent, confidence, extracted fields, property link, draft. Open the linked property/Inbox | "Let me show a new lead arriving live. This is the same pipeline a real WhatsApp webhook uses. In seconds: sale, flat, Baner, 1,450 sq ft, 3 BHK, ₹1.85 Cr, and a reply draft — no typing." |
| **6:30–8:00** | **Properties** | Filter Sale + Kothrud; open a property (e.g. "Kothrud 2 BHK · 1,015 sq ft"); show legal fields, source, confidence, **duplicate candidates**; open **Merge** and explain master selection; click **Verify** on a listing | "This is cleaned inventory. Each record knows where it came from and how confident we are. When two brokers send the same flat, the app spots it and lets the owner merge — with history kept." |
| **8:00–10:00** | **Data quality** | Show 96/100 ring, 4 duplicate groups, 11 integrity issues, review queue; open one duplicate review and merge; show one integrity finding; click **Run scan** and show the result | "This is the data-engineering part: it doesn't just store data, it checks it. Price vs locality benchmark, wrong pincode, missing survey number, 3 BHK in 380 sq ft — it flags everything for a human decision." |
| **10:00–11:30** | **Requirements → Matches** | Open a buyer requirement (e.g. Neha Agarwal, Kharadi/Viman Nagar, budget ₹2.3 Cr); show matches with 98.6 score, reasons, Share/Interested; then **Matches** page | "Buyers are matched automatically with an explainable score — budget fit, locality, BHK, size. The owner sees *why* a property fits and can share it in one click." |
| **11:30–13:00** | **Ask your data** | Ask: *"How many active sale listings are there in Kothrud?"* then *"Average price per sq ft by locality for sale listings"*; show generated SQL, chart, CSV; try *"delete all properties"* to show it's blocked; mention **Change data** mode preview/confirm | "No dashboards to build. Ask in English; the app writes safe, read-only SQL, shows the query it ran, and charts the answer. Writes are only ever a preview you confirm." |
| **13:00–14:00** | **Follow-ups / Imports / website form** | Show 3 open follow-ups (one overdue), imports templates + WhatsApp export, and Settings → WhatsApp & calls → **Website enquiry form** endpoint | "Leads from the website come into the same Inbox. Existing spreadsheets and WhatsApp chat exports can be imported. Follow-ups keep callbacks from slipping." |
| **14:00–15:00** | **Settings + roadmap** | Show masked keys, AI Test buttons, prefilter switch, data-quality thresholds, backup; close with roadmap | "Keys are encrypted and never shown again. Today it uses DeepSeek and ElevenLabs; the same architecture can run fully on-device with local models. Next steps: publish WhatsApp, real business number, Twilio calls, PostgreSQL, and local AI." |

**Photo moment (optional, add about 1 minute):** in **Test console → Photo message**, upload a
photo with a short property caption (e.g. "2 BHK in Kothrud, 950 sqft, 85 lakh") → **Send
photo**. Open the property's **Photos** gallery (auto-attached) and show cover/caption/upload.
Then open the Inbox photo from a buyer and click **Save to property** (or use **Add from Inbox**
in the gallery). Buyers' photos stay unassigned until saved; seller/broker photos around an
offer attach automatically. A demo image can be any JPG/PNG on the laptop.

### Exact Test Console samples

- English: `2 BHK flat for sale in Kothrud, 950 sqft, 85 lakh, semi furnished`
- Marathi/Hinglish: `Plot 2.5 guntha in Hinjawadi, 45 lakh, survey no 123/4, clear title`
- Buyer: `Mujhe Baner me 3 BHK flat chahiye, budget 2 crore tak, ready possession`
- Rent: `2 BHK rent available in Wakad, 25,000 per month, deposit 1 lakh`

### Ask-your-data questions that work well

1. `How many active sale listings are there in Kothrud?`
2. `Average price per sq ft by locality for sale listings`
3. `Show matches above 90`
4. `Which buyers have budget above 1.5 crore?`
5. `Show me the 10 newest listings`
6. `How many calls did we receive this week?`
7. `List pending review items`

### If something fails during the demo

- **No internet / DeepSeek down:** the app automatically falls back to the rules extractor and
  labels it; Test Console still works. Ask gives rules-based answers for common questions.
- **Voice note demo:** ElevenLabs STT is configured; spoken *replies* need the Text-to-Speech
  permission on the ElevenLabs key (check **Settings → AI & voice → Test** beforehand).
- **Live WhatsApp demo:** needs a valid Meta access token (temporary tokens expire in 24h), the
  tunnel running, the Meta webhook verified, the receiving number on the test-number allow-list
  (or a published app + real business number). If any of these are not ready, use the Test
  Console — it runs the identical pipeline. Never demo a live WhatsApp send for the first time
  in front of the client.
- **Avoid destructive clicks:** don't delete listings or merge records you want to show again.

---

## 6. Likely client questions — crisp answers

**Q: Is our data safe? Does it go to the internet?**
The app runs on the owner's laptop and stores everything locally. Only the message text/audio
needed for an AI call goes to DeepSeek/ElevenLabs over HTTPS; nothing is sent to any AI provider
for contacts marked personal. Keys are encrypted/masked, the database is local, and the internet
tunnel exposes only the webhook and website-form paths — all data endpoints return 403 to
outsiders. Enable BitLocker + backups for full protection.

**Q: Does it need internet to work?**
The app, Inbox history, properties, matching and manual workflows work locally. DeepSeek
extraction, ElevenLabs voice and WhatsApp/Twilio need internet. Without AI keys the rules
extractor keeps the pipeline running (clearly labelled).

**Q: Does it invent or guess property details?**
No. The AI must return validated structured fields; anything missing is left empty and flagged.
Low-confidence extractions go to the review queue, not silently into the database. General chat
creates no records.

**Q: Is this official WhatsApp? Will our number get blocked?**
It uses Meta's official WhatsApp Business Cloud API (and Twilio for voice). Replies are sent
only after the owner approves, respecting WhatsApp's 24-hour customer-service window; templates
are needed for business-initiated messages. Use a dedicated business number.

**Q: Can it read Marathi/Hindi voice notes?**
Yes — ElevenLabs Scribe transcribes them and the extractor understands the text. Local
AI4Bharat/faster-whisper models are on the roadmap for on-device transcription.

**Q: Can I still chat personally on this number?**
A number registered to the WhatsApp API cannot be used in the normal WhatsApp app, so personal
chats on the personal number never reach the system. For friends who message the business
number, use **Mark as personal** (stored, never AI-processed) or enable the keyword pre-filter.

**Q: What if the AI makes a mistake?**
The extraction card shows what was understood with confidence; the owner can edit the property,
click Re-extract, or resolve the review item. Every change is audited and can be corrected.
Nothing destructive happens automatically.

**Q: How much does the AI cost?**
Per-message DeepSeek calls are very cheap (fractions of a rupee); ElevenLabs is used only for
voice notes and spoken replies. Usage is logged. The keyword pre-filter and local AI models
reduce cost further. Meta/Twilio/DeepSeek/ElevenLabs are billed to the owner's own accounts.

**Q: Can multiple staff use it / can it run on a server?**
Today it is a single-owner desktop app. Multi-user roles and a small office server are a
phase-2 enhancement; the PostgreSQL backend and API are ready for that step.

**Q: Can it scan 7/12 extracts or sale deeds?**
Not yet — document OCR is planned. For now, photos/documents are stored with the conversation
and the owner can fill legal fields (RERA/survey/CTS) manually or via the extractor.

**Q: What reports can I get?**
Dashboard KPIs/charts, Ask-your-data (any read query, chart + CSV), filtered property CSV
export, and saved queries. PDF report packs are a roadmap item.

**Q: What are the next steps to go live?**
Fix/refresh keys → publish Meta app + real business number (and payment method/templates) →
Twilio for calls → PostgreSQL → import existing data → backup + auto-start. Full checklist:
[GO_LIVE_CHECKLIST.md](GO_LIVE_CHECKLIST.md).

**Q: Why not just use ChatGPT / Excel?**
ChatGPT doesn't receive your WhatsApp messages, keep a structured database, dedupe, validate,
match buyers, maintain audit/history, or work inside a controlled approval workflow. This app
does those as one system — with AI as one component, not the whole product.

---

## 7. Before-the-demo checklist

- [ ] **App running:** double-click `run.cmd` (or it is already running); open
      `http://127.0.0.1:8787`.
- [ ] **Pristine demo data:** `data\mpk.sqlite3` shows **45 properties, 24 requirements,
      18 contacts, 10 conversations, 42 messages, 6 calls, 4 matches, 18 open reviews, 3 open
      follow-ups** and quality **96/100**. If test data crept in:
      close the app, run `python -m app.cli reset-demo --yes` from `backend\` (demo mode only;
      saved settings are preserved), then start again.
- [ ] **Backup before any demo changes:** Settings → System → Backup (or `scripts\backup.ps1`).
- [ ] **AI health:** Settings → AI & voice → **Test** next to DeepSeek (should be green).
      ElevenLabs STT should be green; TTS requires the Text-to-Speech permission on the key.
- [ ] **Live WhatsApp only if needed:** Meta token refreshed (temporary tokens expire in 24h),
      app published (or testing with the allowed test recipients), tunnel running
      (`scripts\start_tunnel.ps1`), Meta callback URL + app Public base URL updated to the
      current tunnel, webhook **Verify and save** green, test recipient added. Otherwise skip
      live WhatsApp and use the **Test Console**.
- [ ] **Browser:** 100% zoom, full screen, close unrelated tabs; keep one extra tab on the
      Test Console.
- [ ] **Optional deep-dive files:** [USER_GUIDE.md](USER_GUIDE.md),
      [ARCHITECTURE.md](ARCHITECTURE.md), [SECURITY.md](SECURITY.md),
      [INTEGRATIONS.md](INTEGRATIONS.md), [ROADMAP_LOCAL_AI.md](ROADMAP_LOCAL_AI.md).

---

## 8. Current status in one glance

| Area | Status |
|---|---|
| Core app (Inbox, extraction, data engineering, matching, quality, Ask, imports, website form, follow-ups, settings, backups) | ✅ Built and tested |
| AI | ✅ DeepSeek extraction/replies/SQL working; ✅ ElevenLabs STT working; TTS needs permission on the key |
| WhatsApp | ✅ Cloud API adapter + webhook verified; test number/inbound tested; ⏳ production needs publishing + real business number + permanent token |
| Calls | ✅ Twilio voice integration implemented & mock-tested; ⏳ needs Twilio account; WhatsApp Business Calling is account-gated |
| Database | ✅ SQLite demo; ✅ PostgreSQL 17 verified end-to-end; client DB setup script ready |
| Local AI | 🔜 provider adapters + roadmap; models not bundled yet |
| Quality | ✅ 412 tests, 53-point smoke suite on SQLite + PostgreSQL, UI build + screenshots |
| Licensing | ✅ Proprietary (all rights reserved), third-party notices included; repo private recommended |

**More detail:** [ARCHITECTURE.md](ARCHITECTURE.md) · [USER_GUIDE.md](USER_GUIDE.md) ·
[GO_LIVE_CHECKLIST.md](GO_LIVE_CHECKLIST.md) · [INTEGRATIONS.md](INTEGRATIONS.md) ·
[ROADMAP_LOCAL_AI.md](ROADMAP_LOCAL_AI.md) · [SECURITY.md](SECURITY.md) ·
[WEBSITE_FORM.md](WEBSITE_FORM.md) · [LICENSING.md](LICENSING.md)
