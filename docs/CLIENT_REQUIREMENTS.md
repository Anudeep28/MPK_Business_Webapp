# Client Setup Requirements — What We Need from MPK Realty

Checklist for installing and running **MPK Property Desk** at the client's office. Use it as
the onboarding questionnaire, the handover list, and the pre-installation checklist.

> **Client-facing step-by-step guide:** send the client
> [MPK_Client_Setup_Guide.docx](MPK_Client_Setup_Guide.docx) (or the
> [PDF](MPK_Client_Setup_Guide.pdf)) — it walks through the Meta WhatsApp fields, DeepSeek and
> ElevenLabs accounts, business details and data templates, with fill-in tables. This page is the
> broader internal checklist (laptop, calls, decisions, etc.).

> **Rule of thumb:** the client's **accounts, numbers, domain and data stay in the client's
> name**. We never ask for laptop/Facebook/email passwords or API keys over chat — secrets are
> entered directly in the app's **Settings** screen (encrypted at rest) or a password manager
> during the setup session.

---

## 0. The short version

| Stage | What the client must provide | Time |
|---|---|---|
| **1 · Install & demo at their place** (no live WhatsApp needed) | A Windows laptop with admin access + internet · business details · optionally a DeepSeek key (better extraction) · optionally ElevenLabs key (voice notes) | ~45 min |
| **2 · Live WhatsApp + AI** | Meta Business Portfolio admin · Meta app + WABA + business number + permanent token + app secret · DeepSeek & ElevenLabs keys (with billing) · a public HTTPS URL (domain + DNS or tunnel) | 2–7 days (Meta verification/review) |
| **3 · Calls** | Twilio account with voice-capable Indian number (or Meta WhatsApp Business Calling enablement) + KYC documents | 1–3 days |
| **4 · Production data** | Existing listings / requirements / contacts (Excel/CSV or sheets) · optional WhatsApp chat exports · sample messages · locality/price-band input · legal/consent confirmation | 1–2 days |
| **5 · Go-live** | Payment methods on AI/Meta/Twilio · named tunnel/domain · backup destination · training slot | — |

**Not needed for a local demo:** Meta, Twilio, domain, PostgreSQL, or any AI key. The app runs
with a Test Console, seeded demo data, and a rules-based extractor. Start there if the client
wants to see it working first.

---

## 1. Laptop, network and access (must-have)

| Item | Exact requirement | Why / notes |
|---|---|---|
| Machine | Windows 10 or 11, **64-bit** laptop/desktop that stays at the office | Tested on Windows 11. Mac/Linux not packaged today. |
| Admin access | A Windows account that can install software (Python/Node or our prebuilt bundle, cloudflared, PostgreSQL if chosen), allow antivirus exceptions, and run PowerShell scripts | Needed once for setup; ask who holds the admin account. |
| Hardware | **8 GB RAM recommended** (4 GB minimum) · **8 GB free disk** recommended (~1.5 GB install + database + media; more if backups/local AI later) | AI runs in the cloud today, so no GPU needed. |
| Screen/browser | 1366×768 minimum; 1440×900+ recommended · Edge or Chrome (current) · 100% zoom | The demo screenshots use 1440×1400. |
| Software | **Python 3.10–3.13** (64-bit, "Add to PATH") · **Node.js 18+ LTS** (only to build the web UI) | If the client's IT will not allow developer tools, tell us — we can prepare a **prebuilt bundle** so only Python is required (or test whether a portable handover works for them). |
| Database | Default: **SQLite** (zero setup, `data\mpk.sqlite3`). Production: **PostgreSQL 17** installed locally by us, or existing PostgreSQL 14+ | For local install we need the `postgres` superuser password once. For an existing server: host, port, DB name, admin user, app user/password, read-only user/password, SSL details, VPN access. |
| Installation folder | Local disk (e.g. `C:\MPK_Property_Desk`), **not inside OneDrive/Dropbox/network share** for the live database | Cloud-synced folders can lock SQLite. Backups can go to OneDrive/Google Drive/external drive. |
| Internet | Stable broadband, outbound HTTPS 443, ≥ 5 Mbps. No static IP or port-forwarding needed if using a tunnel | Must be allowed to reach: `api.deepseek.com`, `api.elevenlabs.io`, `graph.facebook.com`, `api.twilio.com`, Cloudflare tunnel edge (`*.trycloudflare.com`; named tunnel: `*.argotunnel.com` / `region1.v2.argotunnel.com`), and during setup `pypi.org` + `registry.npmjs.org`. If there is a proxy/firewall, give us proxy details. |
| Power/sleep | Laptop plugged in; **sleep/hibernate disabled** when running; optionally auto-start at login | Live WhatsApp/website leads stop when the laptop sleeps. |
| Antivirus/firewall | Allow `python.exe`, `cloudflared.exe`, and the install folder; no inbound firewall rule needed (we connect out) | Corporate AV can block tunnels — confirm with IT. |
| Remote/onsite access | On-site setup preferred; otherwise screen-share or a remote tool the client approves (AnyDesk/TeamViewer/Quick Assist). We don't need their passwords | The client can type credentials themselves during the session. |
| Security basics | Windows password on; **BitLocker** enabled (customer data on disk); Windows time sync (Asia/Kolkata) | Strongly recommended before importing real customer data. |

---

## 2. Accounts and credentials (live use)

### 2.1 Meta WhatsApp Cloud API — WhatsApp messages

**In the app: Settings → WhatsApp & calls → Meta WhatsApp Cloud API**

| App field | Exact value to collect | Where the client finds it |
|---|---|---|
| Phone number ID | 15–16 digit numeric ID of the business number | Meta app → WhatsApp → API Setup |
| WABA ID | WhatsApp Business Account ID ("Messaging account ID") | Meta app → WhatsApp → API Setup |
| Access token | **Permanent System User token** (not the 24-hour temporary token) with `whatsapp_business_messaging` + `whatsapp_business_management` | Business Settings → Users → System users → Generate token |
| App secret | Meta app secret (used to verify webhook signatures) | Meta app → App settings → Basic |
| Webhook verify token | A random phrase we generate (or client generates); must be the **same** in Settings and Meta | Meta app → WhatsApp → Configuration → Webhook → Verify token |
| API version | Latest supported Graph version; we keep the app default | Meta app docs / API Setup |

**Also needed for setup, account access and production approval (not all stored in the app):**

- **Meta Business Portfolio (Business Manager) ID**, and the name/email of the administrator. We may need admin/developer access (or do it on a screen-share).
- **Meta App ID** and the app's **App mode** (Development vs Live).
- **Dedicated business phone number** for the WABA:
  - able to receive the OTP;
  - **not currently active in the WhatsApp app or WhatsApp Business app** — a number on Cloud API cannot be used in the normal app; migrating removes existing chat history, so export chats first;
  - WhatsApp display name the client wants; two-step verification PIN if already set.
- **Business verification documents** (as applicable): GST/Udyam/company incorporation, PAN, address proof, business website, business email/phone. Legal name must match.
- **Payment method** attached to the WABA (Meta charges per conversation/template; client-owned billing).
- **Publish app to Live** after verification/display-name approval; real customer messages are not delivered while the app is unpublished.
- **Test recipients** (up to 5 numbers) if testing on Meta's free test number first — e.g. the owner's phone `+91 …`.
- **Message templates** (if we want follow-ups outside WhatsApp's 24-hour customer-service window): content in English/Hindi/Marathi, category, and who approves them.
- **Opt-in confirmation** for imported contacts; WhatsApp Business Policy acceptance.
- Handover of **WhatsApp Business Calling**: ask whether they want native WhatsApp calling. It is gated per account; otherwise inbound calls use Twilio.

**Client must do (we can guide on a screen-share):** create/own the Meta Business Portfolio, complete business verification, add the payment method, publish the app, approve the number/display name, approve templates. Ask **who is the Meta Business admin** and whether they can be available for 20 minutes.

### 2.2 Twilio — phone calls (and optional WhatsApp fallback)

**In the app: Settings → WhatsApp & calls → Twilio**

| App field | Exact value to collect |
|---|---|
| Account SID | Twilio account SID (`AC…`) |
| Auth token | Twilio auth token (secret — enter in Settings, not chat) |
| Voice from | Voice-capable Indian number in `+91…` format (required for calls) |
| WhatsApp from | Twilio WhatsApp sender (`whatsapp:+91…`), if Twilio WhatsApp is used |

**Also needed:** Twilio account with billing; **India number regulatory KYC** (business registration/GST, PAN, address proof, authorized signatory — requirements per Twilio); confirmation of expected call volumes; who answers the calls.

Webhook paths we configure on the Twilio number:
- Voice: `https://<public-url>/api/webhooks/twilio/voice`
- Call status: `https://<public-url>/api/webhooks/twilio/status`
- Recording: `https://<public-url>/api/webhooks/twilio/voice/recording`
- Twilio WhatsApp (only if used): `https://<public-url>/api/webhooks/twilio/whatsapp`

If calls are not needed at go-live, leave the voice provider as **Simulator**; Twilio can be added later.

### 2.3 DeepSeek — AI extraction, reply drafting, summaries, Text-to-SQL

- API key from <https://platform.deepseek.com> (**API keys**), with account balance.
- Account email / billing owner; preferred model (`deepseek-chat` is the default).
- **Settings → AI & voice → DeepSeek API key**, then **Test LLM**.
- Key must be client-owned for production (or explicitly a temporary key for the demo).
- Optional: agree a monthly usage cap / who tops up the balance.

### 2.4 ElevenLabs — voice-note transcription (STT) and spoken replies (TTS)

- API key with **Speech to Text** and **Text to Speech** permissions enabled on the key.
- Subscription plan that covers STT + TTS usage; billing owner.
- Voice IDs for English / Hindi / Marathi (optional — defaults are available; client can pick voices).
- **Settings → AI & voice → ElevenLabs API key**, then **Test STT / TTS**.
- If they don't need voice notes or spoken replies, AI text features still work without this key.

### 2.5 Public HTTPS address, domain and tunnel

Needed for Meta/Twilio webhooks and the website form — not for local use.

| Option | What the client needs to provide |
|---|---|
| **Named Cloudflare Tunnel (recommended for production)** | A domain (theirs or purchased) · Cloudflare account (free plan is enough) · DNS access (or a website developer who can add a CNAME) to point e.g. `crm.theirdomain.in` → the tunnel · who manages DNS |
| **Quick Cloudflare tunnel (testing only)** | Nothing — free; URL changes every restart, so only good for UAT, not Meta production |
| Existing HTTPS server / reverse proxy | Server details, TLS, who manages it; more setup work |

No static IP or router port-forwarding is required with Cloudflare Tunnel.

### 2.6 Website enquiry form (optional)

- Website URL and who can edit it (CMS, developer, or HTML access).
- Where leads should land (same Inbox) and the source label (e.g. `homepage`, `google-ads`).
- Privacy/consent wording to display on the form.
- Snippet to embed: [WEBSITE_FORM.md](WEBSITE_FORM.md) → `POST https://<public-url>/api/public/enquiry`.
- No website domain needs to be added to CORS; the endpoint accepts cross-origin posts.

---

## 3. Business profile and content

**Settings → Business** (exact fields):

| Field | Example / notes |
|---|---|
| Business name | Legal/brand name shown across the app (e.g. "MPK Realty") |
| Tagline | Short line under the name, e.g. "Property consultants · Pune" |
| City | Pune |
| Owner name | Full name used in greeting (first name shown) |
| Owner phone | Business contact number |
| Owner email | Business email |
| Office address | Full office address (also useful for Meta business verification) |
| Default language | English / Hindi / Marathi |
| Reply languages | Typically all three; customer's language is auto-detected |
| Auto-detect language | Keep on |

**Also ask for:**

- **Business hours** and who handles calls during/after hours; call routing/forwarding preference.
- **WhatsApp display name** to submit to Meta; legal business name for verification.
- **Call greetings** in English/Hindi/Marathi (defaults exist; optionally customise) and reply tone/sign-off.
- **Locality dictionary**: their operating areas and local spellings/aliases, pincodes, and typical
  ₹/sq ft ranges if different from the Pune defaults. This drives recognition, dedupe and price
  sanity checks.
- **Logo/brand assets** (optional): logo, colours, letterhead — for the UI/branding if wanted.
- **10–20 real enquiry examples** (English/Hindi/Marathi, text + voice) to tune extraction;
  remove personal data if preferred.
- **Reply policy**: who approves drafts; whether auto-send is ever allowed; keyword prefilter
  on/off; whether friends/family contacts should be marked personal.

---

## 4. Existing data to import

The app imports CSV (Excel can be saved as CSV) — templates are downloadable in **Imports**:

**Properties CSV** (`mpk-properties-template.csv`):
`title, transaction_type, property_type, locality, pincode, address, bhk, bathrooms, area_sqft,
price_inr, deposit_inr, maintenance_inr, furnishing, floor_text, description, contact_name,
contact_phone`

**Requirements CSV** (`mpk-requirements-template.csv`):
`contact_name, contact_phone, intent, property_types, localities, budget_min, budget_max,
area_min_sqft, area_max_sqft, bhk, furnishing, urgency, notes`

**Contacts CSV** (`mpk-contacts-template.csv`):
`name, phone, email, company, roles, language, notes, tags`

**Also request:**

- Any existing exports from their current CRM / Excel / Google Sheets — sample first, then full.
- **WhatsApp business chat exports** (optional history): `.txt` without media, ≤300 messages per
  file; only business chats; not personal chats.
- **Photos / floor plans / brochures** — once the app is installed, photos can be uploaded
  directly in each property's **Photos** gallery (JPG/PNG/WebP/GIF or PDF), and photos sent on
  WhatsApp can be saved to a property from the Inbox. A one-time bulk import of an existing
  photo library and automatic linking to listings is not part of the standard setup — share a
  sample folder and we'll advise the best approach for your volume. WhatsApp photos are stored
  automatically.
- **Volume estimates**: number of active listings, buyer/tenant requirements, WhatsApp
  messages/day, voice notes/day, calls/day, number of staff who need access.
- **Data ownership & consent**: written confirmation they may import the contacts/chats; confirm
  the source of truth when message and sheet disagree.
- **Existing tools** to keep in sync (portal leads, Google Sheets, CRM) — today the app supports
  WhatsApp, calls, website form, CSV + WhatsApp-export imports; portal/email leads would be a
  separate integration.

---

## 5. Decisions to confirm before go-live

- [ ] Who is the **primary owner/admin** of the workspace and who approves AI reply drafts.
- [ ] **Workspace owner** and whether multiple staff need access — the app is single-user on one
      laptop today; multi-user/office server is a phase-2 change.
- [ ] Replies: **approval required** (recommended) vs auto-send; languages; call greetings.
- [ ] Calls: Meta WhatsApp Business Calling vs **Twilio** vs no calls at launch; who answers.
- [ ] Database: **SQLite** for evaluation → **PostgreSQL** for production; who has the `postgres`
      password / existing server details.
- [ ] Web URL: named tunnel on a **client subdomain** vs quick tunnel for UAT only; who controls DNS.
- [ ] Website form: yes/no; who embeds it; consent text.
- [ ] Demo data to be replaced with real data — when; should the seeded demo workspace be cleared.
- [ ] Dedupe: auto-merge stays **off** by default; who resolves duplicate/integrity reviews.
- [ ] Backup destination & schedule (daily; 14-day retention in `data/backups`), BitLocker, who
      verifies restores.
- [ ] Budget owner + cap for Meta / Twilio / DeepSeek / ElevenLabs; who tops up balances.
- [ ] **Go-live date**, UAT window, training slot (1–2 power users), support contact.
- [ ] Whether we may access their Meta/Twilio/Cloudflare for setup (screen-share or temporary
      admin), and **removing our access after handover**.

---

## 6. Legal and compliance

- [ ] Meta business verification documents ready (legal name, address, registration/GST, PAN,
      website, business email/phone); WhatsApp Business Policy accepted.
- [ ] Twilio India KYC documents ready (if calls are used).
- [ ] **WhatsApp opt-in**: confirmation that imported contacts expect messages; no purchased lists.
- [ ] Privacy notice / consent text for the website form; internal privacy policy; **DPDP Act**
      handling; who can see customer data.
- [ ] Data-retention / deletion policy: how long messages, media, recordings and backups are kept.
- [ ] Explicit permission to import WhatsApp chat exports and existing customer data.
- [ ] License agreement (proprietary — see [LICENSING.md](LICENSING.md)); NDA/DPA if their legal
      team needs one.
- [ ] Agreement that message text/audio is sent to **DeepSeek/ElevenLabs** (cloud AI) for
      processing; personal contacts are excluded; local AI is on the roadmap.
- [ ] Backup location: if backups go to cloud storage, that data leaves the laptop — confirm
      the client approves the destination.

---

## 7. What we do NOT need from the client

- ❌ No laptop password, Facebook password, email password or `postgres` password sent over chat;
  the client types them during setup or uses a password manager.
- ❌ No API keys / auth tokens pasted into chat or email — enter them in **Settings** (encrypted)
  or a secure vault during the setup session.
- ❌ No personal WhatsApp number or personal chats — a dedicated business number is strongly
  recommended.
- ❌ No server, static IP, domain or port-forwarding for a local install/demo.
- ❌ No credit-card details to us — AI/Meta/Twilio bills are paid directly by the client's own
  accounts.
- ❌ No custom development for their existing CRM at this stage; exports/imports cover the
  initial data load.

---

## 8. One message you can copy to the client

> Hello! To set up MPK Property Desk at your office, please share the following:
>
> **1. Laptop & access** — Windows 10/11 laptop with admin access, 8 GB RAM (4 GB min), ~8 GB
> free disk, stable internet; who can unlock it and install software; available time for a
> 45-minute setup session (on-site or screen-share). If installing Python/Node is restricted,
> tell us.
>
> **2. Business details** — business name, owner name, phone, email, office address, languages
> (English/Hindi/Marathi), business hours, WhatsApp display name, and any locality/price-band
> changes from the Pune defaults.
>
> **3. For live WhatsApp** — Meta Business Portfolio admin access, Meta app + WhatsApp product
> enabled, WABA ID, Phone number ID, App secret, a permanent System User token, app business
> verification documents, payment method, and the dedicated business number (not currently on
> the WhatsApp app). Also: who is the Meta Business admin?
>
> **4. For AI** — DeepSeek API key (with balance) and ElevenLabs API key (with Speech-to-Text
> **and** Text-to-Speech enabled + voice preferences). Accounts stay in your name.
>
> **5. For calls (optional)** — Twilio Account SID, Auth token, voice-capable Indian number,
> WhatsApp sender (if Twilio WhatsApp), and Twilio India KYC documents.
>
> **6. Domain / website** — domain and who controls DNS (for a stable `crm.yourdomain.in`
> webhook address); whether the website contact form should feed the CRM and who can edit the site.
>
> **7. Existing data** — current property listings, buyer requirements, contacts (Excel/CSV/
> sheets), any WhatsApp chat exports, sample messages (10–20), photos if relevant, and expected
> daily volumes.
>
> **8. Decisions** — who approves replies, who will use the app, whether the demo data should be
> replaced, backup destination, and your preferred go-live date.
>
> Please **do not send passwords or API keys in chat** — we will enter them together in the
> app's encrypted Settings screen (or through a secure vault) during setup.

---

## 9. Suggested order of work

1. **Collect §1 (laptop) + §3 (business details).** Do the local install with demo data and run
   the Test Console — works without Meta, Twilio, PostgreSQL or even an AI key.
2. **Get DeepSeek + ElevenLabs keys** → Settings → AI & voice → Test LLM / STT / TTS.
3. **Collect existing data** in parallel; import a sample and validate; then full import.
4. **Meta:** create/confirm Business Portfolio → business verification → dedicated number +
   WABA → permanent token/app secret → tunnel/domain → webhook verify → test recipients →
   test messages → publish Live → templates.
5. **Twilio** (if calls): account + number + KYC → webhooks → test inbound/outbound.
6. **PostgreSQL** (production), backups (Task Scheduler + 14-day retention), BitLocker.
7. **UAT** with real samples; clear demo data; train users; go live.
8. **Handover:** documents, account ownership, remove temporary access, support contact.

---

*Related: [GO_LIVE_CHECKLIST.md](GO_LIVE_CHECKLIST.md) · [DEPLOYMENT.md](DEPLOYMENT.md) ·
[INTEGRATIONS.md](INTEGRATIONS.md) · [SECURITY.md](SECURITY.md) · [LICENSING.md](LICENSING.md)*
