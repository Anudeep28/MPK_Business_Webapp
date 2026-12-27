# Go-Live Checklist — what is left and what is needed from you

> For a fresh install at the **client's office**, use
> [CLIENT_REQUIREMENTS.md](CLIENT_REQUIREMENTS.md) — the complete checklist of laptop, accounts,
> credentials, business details, data and decisions to collect from the client. This page records
> the earlier preparation done on the development laptop.

_Last verified: 12 December 2026. App version 0.1.0._

## Where the app stands today

Working end-to-end on this laptop right now (demo workspace, 45 listings / 24 buyer
requirements / 10 conversations / 6 calls):

- WhatsApp / call ingestion (Meta Cloud API + Twilio adapters, plus a Test Console that
  simulates the full pipeline without any account).
- AI extraction with DeepSeek **when a valid key is configured**; otherwise the built-in
  rules extractor (English/Hindi/Marathi, lakh/crore, guntha/acre, Pune localities).
- Data engineering: normalisation, duplicate detection + merge, integrity checks, review
  queue, quality score, explainable buyer↔listing matching.
- Guarded Text-to-SQL ("Ask your data"), imports (CSV + WhatsApp export), follow-up tasks,
  dashboard, Inbox with AI reply drafting and approval, settings with encrypted secrets.
- 396 automated tests; 53-point smoke suite verified on SQLite **and** PostgreSQL 17.

## Verification of the credentials you provided

Your keys were found in `.env.example` (a git-tracked template). They have been moved to
the git-ignored `.env` and the template was restored. Live checks:

| Provider | Result | What it means |
|---|---|---|
| DeepSeek (`sk-…e9c5`) | ❌ **401 — API key invalid** | DeepSeek rejects the key itself. |
| ElevenLabs — Speech to Text | ✅ **works** | Voice-note transcription is ready. |
| ElevenLabs — Text to Speech | ❌ **permission missing** | Key lacks `text_to_speech`. |

> Security note: because the keys were written into a tracked template file, rotate
> them after fixing the two problems below if this folder was ever zipped, shared or
> committed elsewhere. Enter new keys in **Settings → AI & voice** (encrypted in the
> local database) or in `.env` — never in `.env.example`.

---

## Part 1 — What is required from your side (blocking or decision points)

### 1. Fix the DeepSeek key (needed for the high-quality extraction you asked for)

- [ ] Log in at <https://platform.deepseek.com> → **API keys** → create a new key.
- [ ] Check the account has balance (DeepSeek returns `401` for deleted/expired keys;
      insufficient balance normally returns a different error).
- [ ] Paste it in **Settings → AI & voice → DeepSeek API key** and click **Test LLM**
      (or put `MPK_DEEPSEEK_API_KEY=...` in `.env` and restart).
- [ ] Optional: set the model/keep `deepseek-chat`.

Until this is fixed the app still works fully on the rules extractor; replies and
Text-to-SQL answers are more limited and labelled "rules-based".

### 2. Fix the ElevenLabs key permissions (needed for spoken replies)

- [ ] In ElevenLabs → **API Keys**, edit this key and enable **Text to Speech**
      (`text_to_speech`). Optionally also enable `user_read` so the Test button can show
      account details.
- [ ] Keep **Speech to Text** enabled (already working).
- [ ] Paste the new key in **Settings → AI & voice** → **Test STT/TTS**.
- [ ] Choose voices (optional): copy voice IDs for English / Hindi / Marathi and paste
      them in the same tab.

### 3. Choose and provision the WhatsApp channel

The app supports both; pick one (or start with Twilio for speed and add Meta later).

**Option A — Meta WhatsApp Cloud API (official, recommended long term)**
- [ ] Meta Business account + a Meta app with the WhatsApp product.
- [ ] A WhatsApp Business Account (WABA) and a phone number (start with the free test
      number, move the real business number later).
- [ ] Collect: **Phone number ID**, **WABA ID**, **permanent System User access token**,
      a **verify token** you invent, and the **App secret**.
- [ ] Run a public HTTPS tunnel on this laptop (e.g. `cloudflared tunnel --url
      http://127.0.0.1:8787`, or `scripts\start_tunnel.ps1`), set it as **Public base URL**
      in Settings, and paste the webhook URL shown there into Meta → WhatsApp →
      Configuration: `https://<tunnel>/api/webhooks/whatsapp`, subscribe to `messages`,
      `message_status` (and `calls` if eligible).
      **Order matters for security:** enter the Meta **verify token + app secret** in
      Settings *before* pointing the webhook at the tunnel — public webhook calls are
      rejected until the secret is configured, and every other path through the tunnel
      returns HTTP 403 (see [docs/SECURITY.md](SECURITY.md)).
- [ ] Business verification + display name approval (Meta review), then **publish the
      Meta app (App mode → Live)** — real inbound webhooks are not delivered while the app
      is unpublished; test-number testing works before that
      ([docs/META_APP_PUBLISHING.md](META_APP_PUBLISHING.md)).
- [ ] For messages sent more than 24h after the customer's last reply, create approved
      **message templates** (e.g. "new listing alert").
- [ ] **WhatsApp Business Calling** is allow-listed per account in many regions; request
      it from Meta. Until approved, inbound/outbound phone calls use Twilio (Option B).

**Option B — Twilio (fastest for live calls and WhatsApp testing)**
- [ ] Twilio account with a **voice-capable Indian number** and (for WhatsApp) the
      WhatsApp sender / sandbox.
- [ ] Collect **Account SID**, **Auth token**, WhatsApp sender, voice number.
- [ ] Point the number's voice webhook to
      `https://<tunnel>/api/webhooks/twilio/voice` and the status callback to
      `/api/webhooks/twilio/status`.
- [ ] Paste credentials in **Settings → WhatsApp & calls** and use **Test**.
- [ ] Check Twilio's India per-minute / per-message pricing before going live.

### 4. Decide the production database

- [ ] The app is verified on **PostgreSQL 17** (I ran it against a throwaway instance).
      This laptop already has PostgreSQL 17 running on port **5433**.
- [ ] Option 1: run `scripts\setup_postgres.ps1` yourself — it asks for the `postgres`
      super-user password, creates `mpk_app` + read-only `mpk_ro`, the `mpk_property`
      database, and writes `.env`.
- [ ] Option 2: give me the `postgres` password and I will run and verify it end-to-end.
- [ ] Until then the app uses SQLite at `data/mpk.sqlite3` (fine for evaluation, but
      PostgreSQL is what you specified for production — backups/concurrency are better).

### 5. Decide when to switch from demo data to real data

- [ ] Use a **dedicated business WhatsApp number**; personal chats on a personal number
      never reach this system. Messages that do reach the business number are always
      stored, but only business intents become property/requirement records, and only
      business conversations get AI reply drafts. Mark friends/family contacts with the
      `personal` tag so they are never AI-processed.
- [ ] Close the app, delete `data\mpk.sqlite3` (and `data\media` demo files), set
      `MPK_SEED_DEMO_DATA=false` in `.env`, restart. The workspace starts clean.
- [ ] Enter your real business details in **Settings → Business**.
- [ ] Tune **Settings → Localities** (Pune areas, aliases, pincodes, ₹/sqft bands) — this
      drives locality recognition, duplicate detection and price-sanity checks.
- [ ] Optional: wire the **website enquiry form** (`POST /api/public/enquiry`, toggle in
      Settings → WhatsApp & calls; snippet in [WEBSITE_FORM.md](WEBSITE_FORM.md)).
- [ ] Import existing data: **Imports** → contacts CSV first, then properties/requirements,
      and WhatsApp chat exports (`.txt`, 300 messages per file).
- [ ] Optional: send 10–20 of your real message examples (English/Hindi/Marathi, including
      brokers quoting guntha/acre land) so extraction/reply prompts can be tuned to your
      vocabulary.

### 6. Operational basics

- [ ] Keep Windows account password-protected / BitLocker on (customer data on disk).
- [ ] Schedule a daily backup: Task Scheduler → `scripts\backup.ps1` (keeps 14 days in
      `data\backups`) or click **Settings → System → Backup** before closing.
- [ ] Decide whether the app should start automatically at login (shortcut in the Startup
      folder, or Task Scheduler).
- [ ] Keep the tunnel running only while you need live WhatsApp/calls; rotate tokens if the
      laptop is lost.
- [ ] If you want the app on your phone/office LAN, say so — it needs a VPN/tunnel and an
      access token (`MPK_ACCESS_TOKEN`).

---

## Part 2 — What is left on the engineering side (not blocking go-live)

These are improvements I recommend for phase 2, in priority order:

1. **Calls page in the UI** — call records already exist via API and show in the Inbox and
   contact drawer, but there is no dedicated list/report screen. ~0.5 day.
2. **Template-message campaigns** — send approved WhatsApp templates to a filtered buyer
   list (outside the 24h window). Backend/API groundwork exists; needs UI + queue. ~1 day.
3. **Local AI installation (your requirement #5, later phase)** — faster-whisper STT +
   AI4Bharat IndicTTS / Ollama local LLM, so voice and text never leave the laptop.
   Documented step-by-step in `docs/ROADMAP_LOCAL_AI.md`. ~1–3 days + hardware/model setup.
4. **Document OCR** — read 7/12 extracts, sale deeds and RERA certificates from photos/PDFs
   and auto-fill survey/CTS/RERA fields. ~2 days.
5. **Migrations + versioned upgrades** — currently the app creates/updates tables on start
   (fine for one laptop). A proper migration tool matters once you upgrade often. ~1 day.
6. **Multi-user / roles** — today it is a single-owner app on one laptop. Needed only if an
   assistant will also work in it. ~2 days.
7. **Automatic backups + retention for media**, richer reports/PDF exports, match feedback
   learning, and a calls/WhatsApp campaign analytics screen.
8. **Live acceptance testing with real accounts** — once the keys/accounts in Part 1 are
   ready, I can run a full acceptance pass: real WhatsApp message → extraction →
   duplicate → match → approved reply, and a real Twilio call with recording/transcript.

## Part 3 — Suggested go-live sequence

1. Fix DeepSeek key + ElevenLabs permissions (5 minutes) → **Settings → Test** both green.
2. Set up PostgreSQL (Part 1.4) and confirm **Settings → System** shows PostgreSQL.
3. Configure Meta/Twilio (Part 1.3), tunnel up, send one real WhatsApp message and make one
   real call; confirm they appear in Inbox with extraction/transcript.
4. Clean the demo data (Part 1.5), tune localities, import your real contacts/listings.
5. Run **Data quality → Run scan**, resolve the first review queue, verify **Matches**.
6. Set up daily backups and (optionally) auto-start.

## Part 4 — Known limitations (by design or external)

- WhatsApp Business Calling is beta/allow-listed per Meta account; Twilio covers calls now.
- No auto-send of replies: every outbound message is approved by you (safer, and required
  by the WhatsApp 24h rule outside templates).
- Single-user local app; no login PIN yet (localhost only). Remote access needs a token/VPN.
- Evolving schema: this installation uses automatic table creation, not migrations.
- DeepSeek/ElevenLabs are the only live AI providers verified; local providers are adapters
  with installation instructions, not bundled models.
- OCR of property documents and WhatsApp template campaigns are not built yet.
