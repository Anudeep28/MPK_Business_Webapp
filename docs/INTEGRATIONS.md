# Integrations Guide

How to connect MPK Property Desk to real communication and AI services. All
credentials can be entered in **Settings** (stored encrypted in the local database) or
set in `.env` (environment values win over database values). Only the pieces you need
have to be configured — the built-in rules extractor, simulator and SQLite/SQLite demo
work without any of them.

| Capability | Without credentials | With credentials |
|---|---|---|
| Message extraction | Rules engine (common Indian property phrasings) | DeepSeek LLM — much broader language coverage |
| Reply drafting | Bilingual templates | Contextual drafts in en/hi/mr |
| Voice note transcription | Paste a transcript in the test console | ElevenLabs Scribe STT |
| Spoken replies | Text only | ElevenLabs TTS (voice note) |
| WhatsApp text | Test console only | Meta Cloud API or Twilio |
| Phone calls | Simulated call logs | Twilio Programmable Voice |

---

## 1. DeepSeek (LLM)

**Where:** Settings → AI & voice → DeepSeek API key. Or `.env`: `MPK_DEEPSEEK_API_KEY=sk-...`

1. Create an account at <https://platform.deepseek.com> and generate an API key.
2. Paste the key and click **Test LLM**. A success message includes a model reply.
3. Model: `deepseek-chat` (default). Base URL: `https://api.deepseek.com` (compatible
   with the OpenAI Chat Completions API, JSON mode enabled).

What it powers (when configured and `llm_provider` is `auto`/`deepseek`):

- property/requirement extraction from messages and call transcripts (strict JSON,
  validated by Pydantic with a repair retry);
- call summaries and next actions;
- reply drafting in the customer's language;
- Text-to-SQL (read questions and write plans);
- a natural-language explanation of generated SQL.

Cost control: prompts are small (one message at a time) and extraction falls back to
rules on any error. Usage is logged in the `ai_usage` table and shown in System stats.
DeepSeek does not process audio — STT is ElevenLabs or local.

**Compatible local/other LLMs:** set `llm_provider=openai_compatible`,
`MPK_OPENAI_COMPATIBLE_BASE_URL=http://127.0.0.1:11434/v1` (Ollama) or a vLLM URL,
`MPK_OPENAI_COMPATIBLE_MODEL=...`, and the key if required. See the local-AI roadmap.

---

## 2. ElevenLabs (STT + TTS)

**Where:** Settings → AI & voice → ElevenLabs API key. Or `.env`: `MPK_ELEVENLABS_API_KEY=...`

1. Create a key at <https://elevenlabs.io> → Profile → API Keys.
2. Paste and click **Test STT/TTS**.
3. Voice IDs: pick voices from your ElevenLabs workspace and paste the IDs for
   English, Hindi and Marathi (`elevenlabs_voice_id`, `_hi`, `_mr`). If empty, a
   multilingual default voice is used.

Details:

- **STT** uses the Scribe model (`elevenlabs_stt_model`, default `scribe_v1`) with
  automatic language detection; transcripts populate the inbox, call records and the
  extraction pipeline. Audio from WhatsApp is downloaded via the Graph API first.
- **TTS** uses `eleven_multilingual_v2` to produce MP3 voice notes for outbound
  replies when you approve a draft with *send as voice note*.
- Audio formats: OGG/Opus and MP3 from WhatsApp, WAV/MP3 uploads in the test console.
- ElevenLabs is also the STT provider for Twilio call recordings.

Cost note: transcription and synthesis are the two paid operations; drafts are text
(DeepSeek) and are cheaper. If cost matters, keep STT cloud-side and move reply
generation to a local LLM first.

---

## 3. WhatsApp Cloud API (Meta)

This is the official WhatsApp Business Platform API. It requires a **Meta Business
account**, a **WhatsApp Business Account (WABA)** and a phone number. You can start
with the free test number before porting the real business number.

### 3.1 Collect these values
| Value | Where to find it | Settings key |
|---|---|---|
| Phone number ID | Meta app → WhatsApp → API Setup | `meta_phone_number_id` |
| WABA ID | Meta app → WhatsApp → API Setup (shown as "Messaging account ID") | `meta_waba_id` |
| Access token | API Setup → temporary token (24h) or a permanent System User token | `meta_access_token` |
| Verify token | Any secret string you choose | `meta_verify_token` |
| App secret | Meta app → Settings → Basic | `meta_app_secret` |
| API version | e.g. `v23.0` | `meta_api_version` |

**New "Connect on WhatsApp → Basic setup → Step 1. Try it out" screen:** click
**Generate token** (it is shown only once; copy it immediately), then copy the
**Phone number ID** and the **Messaging account ID** (that is the WABA ID) next to the test
number. Use the **API version** shown in the sample `curl` (e.g. `v25.0`) in this app's
`meta_api_version` setting. The "Recipient" field is only for Meta's own test sender — in
this app you never configure the customer number; inbound messages carry it.

Use a **permanent System User token** for production (temporary tokens expire daily).

### 3.2 Configure the webhook

The webhook settings may live under **Overview → Webhooks/Configuration** or the direct
URL `https://developers.facebook.com/apps/<APP_ID>/whatsapp-business/wa-settings/`
depending on the Meta console version.

The app must be reachable on public HTTPS. Start a tunnel beside the app:

```powershell
cloudflared tunnel --url http://127.0.0.1:8787
# or: ngrok http 8787
```

Copy the HTTPS URL into **Settings → WhatsApp & calls → Public base URL**, then in
Meta → WhatsApp → Configuration → Webhook:

- Callback URL: `https://<tunnel-host>/api/webhooks/whatsapp`
- Verify token: the same string you saved in Settings
- Subscribe to fields: `messages`, `message_status` (and `calls` if your account is
  enabled for WhatsApp Business Calling)

Click *Verify and save* — the app answers the `hub.challenge` handshake, validates
`X-Hub-Signature-256` when the app secret is set, and stores raw events for replay.

### 3.3 Publish the app (Development → Live)

New Meta apps are **Unpublished (Development mode)**. That is fine while testing with the
free test number (up to 5 verified recipients, messages marked as test messages, and only
test webhooks / test-recipient traffic). Before real customers can message the business —
and before production inbound webhooks are delivered — the app must be **published
(Live)**, with the real business number, business verification/display-name approval,
payment method, approved templates and a permanent System User token. Full checklist:
[META_APP_PUBLISHING.md](META_APP_PUBLISHING.md).

### 3.4 Sending and receiving

- **Inbound** text, audio (voice notes), images, documents and location messages are
  stored, media is downloaded, and the extraction pipeline runs automatically.
- **Outbound** messages are sent through `POST /{phone_number_id}/messages` (text or
  audio). Replies approved in the Inbox become real WhatsApp messages when this
  provider is active; the simulator keeps them local otherwise.
- WhatsApp rules: replies outside the 24-hour customer service window require approved
  **message templates**. The app supports templates at the API level; the composer is
  intended for replies inside the window. Add templates for follow-ups (e.g. "new
  listing alert") in the Meta console, then extend the reply flow if needed.
- Media is stored in `data/media/` and served read-only at `/media/...`.

### 3.5 WhatsApp Business Calling

Meta's Business Calling API allows a business to call customers inside WhatsApp
(customer permission required; calls can be voice over WhatsApp). The app implements
the webhook handling for call lifecycle events (connect/terminate), records the call,
and can transcribe the recording when one is available. **Availability is
account-gated** (allow-listing/beta in many regions) and requires the business to
request call permissions from the customer. Until your WABA is enabled:

- use **Twilio Programmable Voice** for real phone calls (below), or
- log calls manually/through the test console, and keep the WhatsApp conversation for
  text and voice notes.

The Settings screen marks WhatsApp as configured only when the phone number ID and
token are present; the Test button reports what the API answered.

---

## 4. Twilio (WhatsApp fallback + phone calls)

**Where:** Settings → WhatsApp & calls. `.env`: `MPK_TWILIO_ACCOUNT_SID`,
`MPK_TWILIO_AUTH_TOKEN`.

1. Create a Twilio account and a **voice-capable phone number**.
2. For WhatsApp: enable the WhatsApp sender (sandbox is fine for testing) and note the
   `whatsapp:+1415...` sender.
3. Configure webhooks on the number:
   - *A call comes in* → `https://<tunnel>/api/webhooks/twilio/voice` (HTTP POST)
   - *Call status changes* → `https://<tunnel>/api/webhooks/twilio/status`
   - Recording callback is passed by the TwiML `action` URL automatically:
     `https://<tunnel>/api/webhooks/twilio/voice/recording`
   - Inbound WhatsApp (if using Twilio for WhatsApp):
     `https://<tunnel>/api/webhooks/twilio/whatsapp`
4. Paste the account SID, auth token and phone numbers in Settings, then click
   **Test WhatsApp provider**.

How calls work:

- **Inbound call** → Twilio requests the voice webhook → the app answers with TwiML
  containing a greeting in English/Hindi/Marathi (configurable in Settings) and a
  `<Record>` (max 3 minutes). When the recording is ready, the app downloads it with
  Basic auth, saves it under `data/media/`, transcribes it (ElevenLabs or local STT),
  then runs extraction and summarisation to create/update property/requirement/call
  records.
- **Outbound call** → `POST /api/calls/initiate` creates the call through Twilio; the
  same TwiML flow handles the conversation. (Requires the voice webhook URL to point
  at the tunnel.)
- **Missed calls** still create a `Call` record with outcome `missed`; the dashboard
  flags them for follow-up.
- Requests are validated with the Twilio signature when the auth token is configured.

Twilio pricing is per minute for voice and per message for WhatsApp; check the India
rates before enabling outbound campaigns.

**Exotel / other Indian providers:** the voice layer is provider-based; an Exotel
adapter is a small addition (webhook parsing + outbound API) if Twilio's India pricing
is unattractive. The rest of the pipeline (recording → STT → extraction) is unchanged.

---

## 5. Local network / remote access

- Default: the app listens on `127.0.0.1:8787` and is only reachable from the laptop.
- To open it on the office Wi‑Fi, run with `MPK_HOST=0.0.0.0` (Windows firewall prompt)
  and set `MPK_ACCESS_TOKEN`; include `X-API-Token` for privileged endpoints. Prefer a
  VPN or Cloudflare Tunnel over exposing a port.
- The webhook tunnel only forwards to the app; the UI itself does not need to be public.

---

## 6. Integration checklist

1. [ ] `.env` has a working `MPK_DATABASE_URL` (or SQLite default).
2. [ ] Settings → AI & voice: DeepSeek key tested green (optional but recommended).
3. [ ] Settings → AI & voice: ElevenLabs key tested green (optional).
4. [ ] Test console: message and call flows produce extraction results.
5. [ ] Tunnel running; `public_base_url` set to the HTTPS URL.
6. [ ] Meta webhook verified; a real message arrives in the Inbox.
7. [ ] Approve a draft; the customer receives it (inside the 24h window).
8. [ ] Twilio voice webhook set; an inbound call produces a recording + transcript.
9. [ ] Quality scan has been run once; review queue is empty or intentionally kept.
10. [ ] Backup tested (Settings → System → Backup).
