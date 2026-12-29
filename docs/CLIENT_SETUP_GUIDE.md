# Before you begin

Thank you for choosing **MPK Property Desk**. To run the desk on your own laptop with your own WhatsApp number, AI accounts and property data, we need a few details from you. This guide explains exactly what we need and how to obtain each item, step by step.

Please read this page first. It explains what you will be sharing, how to hand over sensitive information safely, and what to keep ready before you start.


## What's in this guide

| Section | What it covers | Your time |
|---|---|---|
| 1 · Meta WhatsApp Cloud API | A Meta Business account, a WhatsApp Business number and the credentials the app needs to receive and reply to customer messages. | 30–40 min + Meta review |
| 2 · AI accounts | DeepSeek API key for text understanding and replies; ElevenLabs API key for voice notes and spoken replies. | 15–20 min |
| 3 · Business details & content | Business profile, languages, reply preferences, localities/price bands and sample messages. | 20–30 min |
| 4 · Existing data | Listings, buyer requirements, contacts and optional WhatsApp chat exports — templates and what to send. | 30–60 min |


## Three rules for a smooth setup

> **Never send secrets in chat or email**
>
> API keys, access tokens, the Meta app secret and passwords must not be pasted into WhatsApp or email. You will enter them directly in the app's encrypted **Settings** screen during our setup session — or share them through a password manager. In this guide, items marked **SECRET** are never written down here.

> **Keep all accounts in your name**
>
> Create the Meta, DeepSeek and ElevenLabs accounts under your business email and billing. Add us only as a temporary collaborator where needed, and remove our access after handover.

> **Start with Meta first**
>
> Meta's business verification and display-name review can take several days. Begin Section 1 now, then complete Sections 2–4 while you wait.


## What to keep ready

- A Windows laptop with admin access — the laptop/network installation checklist is shared separately.
- A Facebook account that is an **Admin** of your Meta Business Portfolio (you will create one in Step 1 if you do not have it).
- Business documents: legal business name, GST/Udyam/incorporation certificate, PAN, address proof, business website and business email/phone.
- A dedicated business phone number that can receive an OTP and is **not active in the WhatsApp or WhatsApp Business app**.
- A card / payment method for Meta, DeepSeek and ElevenLabs — each is billed directly to you.
- Your current listing/requirement sheets, contact list and a few sample messages.


## How to fill in this guide

Type your answers directly in the shaded **Your answer** columns, or print the guide and write. Mark anything that does not apply as N/A. Return the completed profile (Section 3) and data files (Section 4) with this document. **Do not write secrets in it.**

Menu names in Meta, DeepSeek and ElevenLabs change from time to time. This guide reflects their consoles as of December 2026. If a label differs slightly, use the console's search or contact us.


# 1. Meta WhatsApp Cloud API

This section sets up your official WhatsApp Business number on Meta's WhatsApp Cloud API so the app can receive customer messages and send the replies you approve. Everything is created in your Meta Business Portfolio — you do not need to write code.

> **Read this before you choose a phone number**
>
> Once a phone number is registered to WhatsApp Cloud API, it **cannot be used in the normal WhatsApp or WhatsApp Business app**, and existing chat history does not transfer. If you plan to move your current business number, export the chats you want to keep first. You can use Meta's free test number for the first tests and add your real number before going live. A dedicated business number is recommended.


## 1.1 What you will collect

| Item | Where you will find it | Notes |
|---|---|---|
| Phone number ID | Meta app → WhatsApp → API Setup | Long numeric ID (not the phone number itself). There may be a test-number ID and a production-number ID — we need the production one at go-live. |
| WABA ID (WhatsApp Business Account ID) | Meta app → WhatsApp → API Setup (“Messaging account ID”) | Also visible in WhatsApp Manager → Account overview. |
| App secret | Meta app → App settings → Basic | Used to verify that webhook events really come from Meta. **SECRET.** |
| Permanent access token | Business Settings → Users → System users → Generate token | Starts with `EAA…`. Use a System User token, not the 24-hour test token. **SECRET.** |
| App ID | Meta app → App settings → Basic | Reference for our setup; not secret. |
| Business Portfolio ID | Business Settings → Business info | Reference for our setup; not secret. |
| Verify token | We generate it during setup | A shared phrase you paste into both Meta and the app. Keep it private. |
| Public HTTPS address | Cloudflare quick tunnel for testing; a named tunnel on your domain for production | We set this up. For production, tell us your domain and who controls DNS. |


## 1.2 Before you begin

- A Facebook account that is an **Admin** of your Meta Business Portfolio (Business Manager). If you do not have one, Step 1 creates it.
- Legal details and documents: legal business name, registered address, business website, business email/phone, GST/Udyam/company incorporation and PAN.
- A dedicated business phone number that can receive an OTP and is **not active in WhatsApp or WhatsApp Business app**.
- A credit/debit card for Meta billing — WhatsApp charges are paid directly to Meta.
- Around 30–40 minutes, plus waiting time for Meta review.


## 1.3 Step-by-step setup


### Step 1 — Create or confirm your Meta Business Portfolio

- Go to [business.facebook.com](https://business.facebook.com/) and open **Business Settings** (the gear icon).
- If you do not have a business portfolio, create one: **Business Settings → Create business / business portfolio**. Enter your legal business name, business email and address.
- Open **Business Settings → Business info** and copy the **Business Portfolio ID**.
- Confirm your Facebook account is an **Admin**: **Business Settings → Users → People** should show your name with the Admin role. Add a second admin if possible.
- Have the Meta Business admin available for the setup call (about 20 minutes).


### Step 2 — Create the Meta app

- Go to [developers.facebook.com/apps](https://developers.facebook.com/apps/) → **Create app**.
- Choose the WhatsApp/Business use case (or **Other**, then add the WhatsApp product). Name it e.g. “MPK Property Desk”; use your business email; link your Business Portfolio.
- Open the app dashboard → **App settings → Basic**. Copy the **App ID**.
- On the same page, click **Show** next to **App secret** (Facebook may ask you to re-enter your password) and copy it. **SECRET** — store it in a password manager, never in this document.
- If the WhatsApp product is not listed: app dashboard → **Add product → WhatsApp → Set up**.


### Step 3 — Open your WhatsApp Business Account and copy the IDs

- In the app dashboard open **WhatsApp → API Setup** (newer screens: **Connect on WhatsApp → Basic setup → Step 1 · Try it out**).
- Follow the prompt to create or select your **WhatsApp Business Account (WABA)**. If you are offered the free test number, you can use it for the first tests.
- Copy the **Phone number ID** shown with the sender number. It is a long numeric ID — not the phone number itself.
- Copy the **WhatsApp Business Account ID** (also called **WABA ID** or “Messaging account ID”).
- Note the **API version** in the sample request (e.g. `v23.0`). We set this in the app; you do not need to change it.
- **Do not use the “Generate token” button here for production** — that token expires after 24 hours. Step 6 creates a permanent token.


### Step 4 — Add your real business phone number

- In **API Setup**, click **Add phone number** (or **WhatsApp Manager → Phone numbers → Add phone number**).
- Enter the number in international format (+91 …), the **display name** customers will see (e.g. “MPK Realty”), the category (e.g. Real Estate / Professional services), and your business description, address, website and email.
- Verify the number with the SMS or voice OTP. If Meta asks for a two-step verification PIN, set it and store it safely.
- The number must not be active in the WhatsApp or WhatsApp Business app. If it is, export the chats first, then delete the account in the app (or follow Meta's migration steps) before adding it here.
- After verification, copy the new **Phone number ID** and confirm the **WABA ID**.
- Display-name approval can take minutes to a few days. Make sure it matches your business name and Meta's display-name guidelines.
- **Testing first?** You can skip this step initially and use Meta's free test number with up to 5 test recipients (Step 5). Production requires a real number.


### Step 5 — Add test recipients (for testing before production)

- On **API Setup**, find **To → Manage phone number list**.
- Add up to five phone numbers (your own and colleagues'). Verify each with the OTP.
- While the app is unpublished/development, WhatsApp can only send to these numbers. Add or replace them as needed.
- Note the numbers you added in the handover table.


### Step 6 — Create a permanent System User token

- Go to **Business Settings → Users → System users → Add**.
- Name it “MPK Property Desk”; choose **Admin** (or Employee); create.
- Click **Assign assets**: assign your **app** (manage app / full control) and your **WhatsApp Business Account / Messaging account** (manage WhatsApp Business accounts / full control). Save.
- Select the system user → **Generate new token** → choose your app.
- Token expiration: choose **Never** (or the longest expiry available).
- Select permissions: `whatsapp_business_messaging`, `whatsapp_business_management`, and `business_management` if shown.
- Generate and copy the token immediately (`EAA…`, shown only once). **SECRET.**
- If you lose it, generate a new token and update the app; revoke tokens you no longer use.


### Step 7 — Verify your business and get your display name approved

- **Business Settings → Security Centre → Business verification → Start verification**. Enter legal business details; upload documents (GST/Udyam/incorporation certificate, PAN, address proof, business website, etc.).
- Submit and note the status. Meta review can take several business days.
- Check the display-name status under **WhatsApp Manager → Account tools → Business profile / Phone numbers** and wait for approval.
- Keep your legal name, address and website consistent with the documents.
- Start this early: it can run in parallel with Sections 2–4.
- If Meta asks for App Review or extra access for your use case, we will help you submit it.


### Step 8 — Add a payment method

- Open **WhatsApp Manager → Account tools/Billing → Payment methods**, or **Business Settings → Billing & payments → Payment methods**.
- Add a credit/debit card and complete verification; set auto-recharge if you want.
- WhatsApp charges are billed directly by Meta based on their current conversation/template pricing. Check [Meta's WhatsApp pricing](https://developers.facebook.com/docs/whatsapp/pricing) before going live; keep a payment method on file.
- **Never share card details with us.**


### Step 9 — Connect the webhook (done together during setup)

- This step needs the app running, so we do it together during the setup session.
- In the app: **Settings → WhatsApp & calls** → enter Public base URL, Phone number ID, WABA ID, App secret (**SECRET**) and access token (**SECRET**). We set a Verify token and the app shows its webhook URL.
- Copy these two values from the app: **Callback URL** — `https://<your-public-url>/api/webhooks/whatsapp` — and **Verify token**.
- In Meta: app dashboard → **WhatsApp → Configuration** (or **Configuration → Webhook**) → **Edit**. Paste the Callback URL and the exact same Verify token, then click **Verify and save**. The app answers the challenge automatically.
- Under **Webhook fields → Manage**, subscribe to `messages` and `message_status` (and `calls` only if WhatsApp Business Calling is enabled for your account).
- **Test:** send a WhatsApp message from a verified test recipient to the test number. It should appear in the app's **Inbox** within seconds.
- **If verification fails:** check that the tunnel is running, the verify tokens match exactly, and the app secret is saved — then try again.
- **How the public URL works:** WhatsApp delivers messages to a webhook, so the app needs an HTTPS address reachable from the internet. We use a Cloudflare tunnel: a free quick tunnel for testing (its URL changes on restart) or a **named tunnel** on a subdomain you control (e.g. `crm.yourdomain.in`) for production. For production, tell us your domain and who manages DNS.


### Step 10 — Publish the app to Live

- Complete **App settings → Basic**: app icon, category, privacy policy URL, terms of service URL, contact email and any other required fields.
- Make sure business verification is submitted/approved, the real business number is added, the display name is approved and a payment method is on file.
- App dashboard → **App mode**: switch **Development → Live** (or **Unpublished → Publish / Switch to Live**).
- While the app is in Development, real customer messages are **not** delivered to the webhook — only test recipients and test webhooks work. Once published (Live), production messages arrive.
- After publishing, send a test message from a phone that is **not** on the test recipient list and confirm it appears in the Inbox.
- If you do not see an app-mode switch, your app may use an **Access levels / Standard access** flow instead — ensure your app is published / standard access is on. Contact us if unsure.


### Step 11 — Message templates (optional, for follow-ups after 24 hours)

- WhatsApp allows free-form replies only within **24 hours** of the customer's last message. To follow up later, use an approved **message template**.
- Go to **WhatsApp Manager → Account tools → Message templates → Create template**.
- Category: **Utility** (listing alert, appointment reminder) or **Marketing** (promotions). Add languages English/Hindi/Marathi as needed.
- Name: lowercase with underscores (e.g. `new_listing_alert`). Add a body with placeholders like `{{1}}`, `{{2}}`; optional header/footer/buttons.
- Submit and wait for review (minutes to hours/days).
- Send us the approved template names. Replies inside the 24-hour window work without templates. Bulk/campaign sending is not part of this setup and can be scoped separately.


### Step 12 — WhatsApp Business Calling (optional)

- WhatsApp Business Calling is availability-gated by Meta per account/region. If you want customers to call your WhatsApp number, ask Meta (or your Meta contact) to enable calling for your WABA.
- Once enabled, subscribe to the `calls` webhook field.
- Until then, phone calls can be handled separately (we can set up call tracking through Twilio if you need it) or left out for the first launch.


## 1.4 Handover — Section 1

Fill in what you can below. **Secrets are not written in this document** — they are entered directly in the app during the setup session.

| Item | Your answer |
|---|---|
| Business Portfolio ID |  |
| Meta App ID |  |
| App mode (Development / Live) |  |
| WABA ID (Messaging account ID) |  |
| Phone number ID — production |  |
| Phone number ID — test number (if different) |  |
| Business phone number (+91…) |  |
| WhatsApp display name |  |
| Meta business admin name & email |  |
| Test recipient numbers (up to 5) |  |
| Business verification (not started / submitted / approved) |  |
| Display name status |  |
| Payment method added (Yes / No) |  |
| Templates created (names & languages) — optional |  |
| Domain & DNS owner (for a production URL) |  |


### Secrets — do not write these here

| Secret | Where it goes |
|---|---|
| App secret | Settings → WhatsApp & calls → App secret |
| Permanent System User access token | Settings → WhatsApp & calls → Access token |
| Verify token | Shown in the app and pasted into Meta → Configuration → Verify token; keep it private |

We enter these together during the setup session. Never send them by WhatsApp or email.


## 1.5 Common problems and fixes

| What you may see | Why | What to do |
|---|---|---|
| “Invalid OAuth access token” / 401 (code 190) | The 24-hour temporary token expired, or the token was revoked. | Generate a new permanent System User token (Step 6) and update Settings → WhatsApp & calls → Access token. |
| “Recipient phone number not in allowed list” (code 131030) | The number is not a verified test recipient and the app/number is not live. | Add it in API Setup → Manage phone number list (Step 5), or publish Live with the real number (Step 10). |
| Webhook verification failed | Verify token mismatch, wrong URL, or the app/tunnel is not running. | Start the app and tunnel; check the Callback URL; paste the exact same Verify token; click Verify and save again. |
| Real customers' messages do not arrive | App is still in Development/unpublished, or webhook fields are not subscribed. | Publish the app to Live; subscribe to messages + message_status; confirm the production number and WABA. |
| Cannot add a phone number | The number is still active in the WhatsApp or WhatsApp Business app. | Export the chats you need, delete or migrate the WhatsApp account on that number, then add it. |
| Display name rejected | The name does not meet Meta's display-name rules or does not match the business. | Use your trade/brand name as shown on your documents; adjust and resubmit. |
| Webhook events rejected / signature mismatch | The App secret saved in the app does not match Meta's. | Copy App secret again from App settings → Basic into Settings and save. |
| Business verification is taking a long time | Normal Meta review. | Wait; keep documents clear and names consistent; follow up with Meta support if it takes more than a week. |
| Questions about charges | Meta bills per conversation/template. | Add a payment method; review WhatsApp pricing; we cannot see or charge your card. |


## 1.6 Section 1 checklist

- [ ] Business Portfolio ID noted; Facebook account is Admin of the portfolio
- [ ] Meta app created; App ID noted; App secret stored safely
- [ ] WhatsApp Business Account (WABA) connected; WABA ID + Phone number ID noted
- [ ] Production business number added and verified (or test number ready for first tests)
- [ ] Test recipients added (optional)
- [ ] Permanent System User token generated and stored safely
- [ ] Business verification submitted / approved
- [ ] Display name approved
- [ ] Payment method added on the WABA
- [ ] Webhook verified + messages / message_status subscribed (during setup call)
- [ ] App published to Live
- [ ] Templates submitted (optional, for >24-hour follow-ups)
- [ ] Domain + DNS contact shared (for a stable production URL)


# 2. AI accounts: DeepSeek + ElevenLabs

MPK Property Desk uses two optional AI services. **DeepSeek** handles text: reading property messages, extracting listings and requirements, drafting replies, summarising calls and answering questions about your data. **ElevenLabs** handles voice: transcribing customer voice notes and creating spoken replies. Without keys, the app still works with a built-in rules extractor — the AI makes it much better.

| Provider | What it does | What you will create | Required for |
|---|---|---|---|
| DeepSeek | Text extraction, AI reply drafts, call summaries, Text-to-SQL questions | Account with balance + API key | The full AI text experience (recommended) |
| ElevenLabs | Voice-note transcription (STT) and spoken replies (TTS) | Account with plan + API key + optional voice IDs | Voice notes and voice replies (optional) |

> **Both accounts stay in your name**
>
> Both are billed directly to your card — DeepSeek is prepaid and ElevenLabs works on a monthly plan. Start small and monitor usage in their dashboards. We do not mark up or resell these services.


## 2.1 DeepSeek — text AI


### Step 1 — Create your account

- Go to [platform.deepseek.com](https://platform.deepseek.com/) → sign up or log in with your business email. Complete any email/phone verification.
- Use an email address that your team can access if the account needs recovery.


### Step 2 — Add balance

- Open **Top up / Billing** in the DeepSeek platform and add a payment method; top up a small amount to begin.
- DeepSeek is prepaid: usage is deducted from your balance. Top up again when the balance is low.
- Check **Usage** and the current [Models & Pricing](https://api-docs.deepseek.com/quick_start/pricing/) page for rates.


### Step 3 — Create the API key

- Open **API keys** on [platform.deepseek.com/api_keys](https://platform.deepseek.com/api_keys).
- Click **Create new API key**, name it “MPK Property Desk” and confirm.
- Copy the key immediately (it starts with `sk-…`). It is shown only once. **SECRET.**


### Step 4 — Check the account

- Confirm the balance appears on the **Billing / Usage** page. Set a usage alert if one is offered.
- Note the account email for the handover form below.


### Step 5 — Model

- The app uses `deepseek-chat` by default; DeepSeek currently serves it with its latest Flash model. DeepSeek also lists `deepseek-flash` and `deepseek-v4-pro` on its pricing page.
- If you prefer one of those, set it in **Settings → AI & voice → Model**. Keep the **Base URL** as `https://api.deepseek.com`.
- DeepSeek updates model names occasionally — the **Test LLM** button in the app will tell you if the selected model is unavailable.


### Step 6 — Enter the key in the app

- During the setup session: **Settings → AI & voice → DeepSeek API key** → paste → **Save** → click **Test LLM**.
- The status should turn green. We do not need the key sent to us.


### DeepSeek — what to hand over

| Item | What we need | How to provide it |
|---|---|---|
| API key | Secret key (`sk-…`) | Enter directly in Settings → AI & voice → DeepSeek API key — **do not send by chat** |
| Account email | Who owns billing / can recover the account | Write in the handover form |
| Model | Default `deepseek-chat`, or your choice | App Settings → AI & voice → Model (default is fine) |
| Budget / usage cap | Optional monthly limit | Tell us or note it in the form |


### DeepSeek — troubleshooting

- **401 / invalid API key:** the key was deleted, mistyped or expired → create a new key and paste it again (no spaces).
- **Insufficient balance:** top up in DeepSeek's Billing / Top up page.
- **Model not found:** DeepSeek renamed models → choose the current chat model from Models & Pricing in Settings → AI & voice → Model.
- **Key exposed:** delete it in DeepSeek → API keys immediately, create a new one, and update Settings.


## 2.2 ElevenLabs — voice notes and spoken replies

ElevenLabs converts a customer's voice note into text (Speech to Text) and can turn an approved reply into a voice note (Text to Speech). If you only want text replies, you can enable STT alone or skip ElevenLabs entirely.


### Step 1 — Create your account

- Go to [elevenlabs.io](https://elevenlabs.io/) → sign up or log in with your business email.


### Step 2 — Choose a plan

- Review **Plans / Pricing** and choose a plan that includes **Speech to Text** and **Text to Speech** API access with enough credits for your expected voice-note volume.
- Add your payment method. You can start small and upgrade once you see actual usage.


### Step 3 — Create the API key

- Click your profile/avatar → **API Keys** (or open [elevenlabs.io/app/settings/api-keys](https://elevenlabs.io/app/settings/api-keys)) → **Create API key / Generate new API key**.
- Name it “MPK Property Desk”.


### Step 4 — Enable permissions

- On the key screen, enable **Speech to Text** (`speech_to_text`) and **Text to Speech** (`text_to_speech`).
- Optional: `user_read` (lets the app show account details in a test) and `voices_read` (list voices).
- If you see a **Full access** option and are unsure, choose it. Create/save the key.


### Step 5 — Copy the key

- Copy the key immediately (it starts with `sk_…` and is shown only once). **SECRET.** If you lose it, delete it and create a new one.


### Step 6 — Pick voices (optional)

- Open **Voice Library**, choose a natural multilingual voice for English, Hindi and Marathi, open the voice and copy its **Voice ID** (a long code, not the voice name).
- Enter them in **Settings → AI & voice → Default voice ID / Hindi voice ID / Marathi voice ID**. If left blank, the app uses a default multilingual voice.


### Step 7 — Check models and credits

- The app uses `scribe_v1` for Speech to Text and `eleven_multilingual_v2` for Text to Speech — keep those defaults.
- Confirm your plan and credits under **Usage**.


### Step 8 — Test

- During the setup session: **Settings → AI & voice → ElevenLabs API key** → paste → **Save**, then click **Test STT** and **Test TTS**. Both should be green.


### ElevenLabs — what to hand over

| Item | What we need | How to provide it |
|---|---|---|
| API key | Key with Speech to Text **and** Text to Speech enabled | Enter directly in Settings → AI & voice → ElevenLabs API key — **do not send by chat** |
| Voice IDs (optional) | English / Hindi / Marathi voice IDs | App Settings → AI & voice voice fields, or the handover form |
| Account email / billing owner | Who manages the plan | Write in the handover form |
| Plan / credits | Current plan and expected voice-note volume | Note in the handover form (optional) |


### ElevenLabs — troubleshooting

- **“Key is valid but lacks ‘Text to Speech’ permission”:** edit the key in ElevenLabs → API Keys (or create a new one), enable the Text to Speech scope, save, then click Test TTS again.
- **“Lacks ‘Speech to Text’ permission”:** enable the `speech_to_text` scope on the key.
- **401 / invalid key:** the key was revoked or mistyped → create a new key and paste it again.
- **402 / quota / plan limit:** check your ElevenLabs plan and credits under Usage.
- **STT works but TTS fails:** that is fine — spoken replies need the TTS permission; you can also turn the TTS provider off until it is enabled.
- **Voice sounds wrong:** choose a multilingual voice ID and set the language-specific voice fields.


## 2.3 AI handover summary

| Provider | Item | How to hand it over |
|---|---|---|
| DeepSeek | API key | Settings → AI & voice → DeepSeek API key |
| DeepSeek | Account email / model / budget | Handover form below |
| ElevenLabs | API key (STT + TTS enabled) | Settings → AI & voice → ElevenLabs API key |
| ElevenLabs | Voice IDs (optional) | App Settings or handover form |
| Both | Billing owner / usage cap | Handover form below |

> **Keys stay on your laptop**
>
> When you save a key in Settings it is encrypted in the app's local database, masked on screen, never included in API responses and never sent to us. If a key is ever exposed, revoke it in the provider console immediately and create a new one.

| Handover — AI accounts | Your answer |
|---|---|
| DeepSeek account email / billing owner |  |
| DeepSeek model preference (optional; default `deepseek-chat`) |  |
| ElevenLabs account email / plan |  |
| Chosen voice IDs (English / Hindi / Marathi) — optional |  |
| Monthly budget or usage cap, if any |  |


## 2.4 Section 2 checklist

- [ ] DeepSeek account created; balance topped up
- [ ] DeepSeek API key created and stored safely
- [ ] ElevenLabs account created; plan supports STT + TTS
- [ ] ElevenLabs API key created with Speech to Text and Text to Speech enabled
- [ ] Voice IDs chosen (optional)
- [ ] Keys entered in Settings → AI & voice and Test LLM / STT / TTS passed (during setup call)
- [ ] Billing owner emailed / noted in handover form


# 3. Business details and content

These details tell the desk who you are and how to speak to your customers. They fill the app's **Settings → Business** page and shape the AI's reply style, matching rules and data-quality checks. You can change them inside the app later.


## 3.1 Business profile — fill in

| Field | Used for | Your answer |
|---|---|---|
| Legal business name (as on GST / registration) | Meta verification, official records |  |
| Brand name shown in the app | Header, replies, WhatsApp profile |  |
| Tagline | Sub-heading in the app |  |
| City | Settings, locality defaults |  |
| Owner full name | Dashboard greeting (first name is shown) |  |
| Owner phone | Business contact |  |
| Owner email | Business contact |  |
| Office address (with pincode) | Profile, Meta verification |  |
| Business website | Meta verification, profile |  |
| Business hours | Reply and call expectations |  |
| Default language | First reply language (English / Hindi / Marathi) |  |
| Reply languages | Languages the desk may use (all three recommended) |  |
| WhatsApp display name | The name customers see in WhatsApp |  |
| Business category (Meta) | Meta profile — e.g. Real Estate / Property consultant |  |
| Reply tone & sign-off | Style of AI drafts — e.g. friendly, professional; “— Team MPK Realty” |  |
| Call greetings — English / Hindi / Marathi (optional) | Spoken greeting if calls are enabled later (defaults provided) |  |

Common examples: brand “MPK Realty”; tagline “Property consultants · Pune”; city “Pune”. Do not write secrets in this table.


## 3.2 How the desk should work

The app has sensible defaults. Confirm these, or tell us what you would like changed.

| Setting | Default we will use | Your preference |
|---|---|---|
| Reply drafts wait for your approval | Yes — every draft waits in the Inbox |  |
| Auto-detect the customer's language | Yes — replies in English, Hindi or Marathi |  |
| Draft replies for property offers, requirements and confident enquiries | Yes |  |
| Skip AI for obvious personal chat (keyword prefilter) | Off — every non-personal message goes to AI |  |
| Automatically merge duplicate listings | Off — duplicates go to the review queue |  |
| Personal contacts excluded from AI | Yes — contacts tagged personal / ignore / friend / family |  |
| Extraction confidence below 0.6 goes to review | 0.6 (recommended) |  |
| Website enquiry form | Not connected until you want it |  |


### People and access

| Question | Your answer |
|---|---|
| Primary user — name, role, phone, email |  |
| Person who approves AI reply drafts |  |
| Person who resolves duplicate / data-quality reviews |  |
| Anyone else who needs access? (Today the app runs on one laptop for one user; multi-user comes later.) |  |


## 3.3 Localities and price bands

The app ships with a Pune locality dictionary (80+ areas) including common spelling variants, pincodes and an indicative ₹ per sq ft price band for each area. It uses this to recognise where a property is, spot duplicates, match buyers and flag prices outside the normal range.

Please tell us: the areas you operate in; local spellings/aliases; pincodes; and — if you have them — your own typical ₹ per sq ft bands. If you do not have bands, leave them blank; we will start from the Pune defaults and you can refine them in **Settings → Localities** later.

| Locality | Also written as | Pincode | Typical ₹ / sq ft band | Notes |
|---|---|---|---|---|
|  |  |  |  |  |
|  |  |  |  |  |
|  |  |  |  |  |
|  |  |  |  |  |
|  |  |  |  |  |
|  |  |  |  |  |

Add rows if you need more — or send your list as an Excel sheet. Include both sale and rent areas if they differ.


## 3.4 Sample messages and reply content

To tune the AI to the way your customers actually write, please share 10–20 real examples. Remove or mask names and phone numbers if you prefer.

- 5–10 English, 5 Hindi and 5 Marathi customer messages (at least 3 of each is fine; Hinglish is welcome).
- A mix: property offers from owners/brokers, buyer/tenant requirements, enquiries, and a couple of general messages so the AI learns what to ignore.
- If possible, 2–3 voice-note transcripts — or tell us how customers usually speak.
- 3–5 examples of replies you usually send: price quote, site-visit invitation, asking for photos, brochure sharing — and your preferred sign-off.
- Any phrases or promises the desk should never make.

Return these in a separate document or sheet, or paste them at the end of this guide. We use them only to tune the app.


## 3.5 Section 3 checklist

- [ ] Business profile table filled in (Section 3.1)
- [ ] Reply preferences and approval person confirmed (Section 3.2)
- [ ] People and access details provided
- [ ] Locality list / price bands sent (or notes on what to change)
- [ ] 10–20 sample messages and 3–5 reply examples shared


# 4. Existing data to import

Send us what you already have and we will clean, normalise and map it into the app. You do not need to retype anything. Our import templates are CSV; if your existing file has different columns, send it as-is and we will map it.

> **Start with a sample**
>
> Send 5–10 sample rows first. We will confirm the mapping and tell you if anything is missing, then you can send the complete file(s).


## 4.1 What we can import

| Data | What it becomes | Preferred format | Required? |
|---|---|---|---|
| Property listings | Properties (sale / rent) | CSV or Excel | If you have existing listings |
| Buyer & tenant requirements | Requirements + matches | CSV or Excel | If you have existing leads |
| Contacts / phonebook | Contacts (buyers, sellers, brokers, tenants) | CSV or Excel | Recommended |
| Chat history | Conversations + messages (searchable, extractable) | WhatsApp `.txt` export | Optional |
| Photos / brochures | WhatsApp media is stored automatically; extra photos case-by-case | Folder / Drive link | Optional |


## 4.2 Properties — columns to use

Preferred columns (the import template uses exactly these headings). You can put extra details such as RERA, survey number, ownership or availability inside `description` — or send them as extra columns and we will map them.

| Column | What to put | Example |
|---|---|---|
| title | Short listing headline; generated automatically if blank | 2 BHK flat in Kothrud near Vanaz Metro |
| transaction_type | `sale` or `rent` | sale |
| property_type | `flat`, `rowhouse`, `villa`, `bungalow`, `plot`, `land`, `agricultural_land`, `shop`, `office`, `showroom`, `warehouse`, `industrial_shed`, `pg`, `other` | flat |
| locality | Pune area name | Kothrud |
| pincode | 6-digit pincode | 411038 |
| address | Building / society / road | Vanaz Corner, Kothrud |
| bhk | Number of bedrooms (blank for plots) | 2 |
| bathrooms | Number of bathrooms | 2 |
| area_sqft | Built-up / carpet area in sq ft. For guntha, acre etc., put the unit in the cell or description and we will convert | 950 |
| price_inr | Total sale price in rupees (e.g. 8500000 = ₹85 lakh). For rent: the monthly rent | 8500000 |
| deposit_inr | Rent deposit (rent listings only) | 100000 |
| maintenance_inr | Monthly maintenance | 2500 |
| furnishing | `unfurnished`, `semi_furnished`, `furnished` | semi_furnished |
| floor_text | Floor description | 3rd floor |
| description | Extra details: legal, RERA, survey, availability | Ready possession, covered parking |
| contact_name | Owner / broker who shared the listing | Ramesh Patil |
| contact_phone | +91 phone number | +919876543210 |

**Example row** (one line of the CSV):

```text
3BHK flat in Baner near Balewadi High Street,sale,flat,Baner,411045,Baner Road Pune,3,3,1150,12000000,,3500,semi_furnished,5th floor,Well maintained ready possession,Ramesh Patil,+919876543210
```

Column order follows the template; the first line of your CSV must be the header row. Use numbers only for `price_inr`, `deposit_inr`, `maintenance_inr` and `area_sqft`. Download the ready-made templates from the app: Imports → Properties / Requirements / Contacts → Download template.


## 4.3 Requirements — columns to use

| Column | What to put | Example |
|---|---|---|
| contact_name | Buyer / tenant name | Ramesh Patil |
| contact_phone | +91 phone number | +919876543210 |
| intent | `buy` or `rent` | buy |
| property_types | Comma-separated property types | flat,rowhouse |
| localities | Comma-separated preferred areas | Baner,Balewadi |
| budget_min | Minimum budget in rupees | 8000000 |
| budget_max | Maximum budget in rupees | 15000000 |
| area_min_sqft | Minimum area in sq ft | 900 |
| area_max_sqft | Maximum area in sq ft | 1300 |
| bhk | Comma-separated BHK numbers | 3,3.5 |
| furnishing | `unfurnished`, `semi_furnished`, `furnished` (optional) | semi_furnished |
| urgency | `immediate`, `one_to_three_months`, `three_to_six_months`, `flexible` | immediate |
| notes | Anything else useful | Ready possession preferred; site visit on weekend |

**Example row:**

```text
Ramesh Patil,+919876543210,buy,"flat,rowhouse","Baner,Balewadi",8000000,15000000,900,1300,"3,3.5",semi_furnished,immediate,Ready possession preferred
```

In the actual template the columns follow the order shown in the table: contact_name, contact_phone, intent, property_types, localities, budget_min, budget_max, area_min_sqft, area_max_sqft, bhk, furnishing, urgency, notes.


## 4.4 Contacts — columns to use

| Column | What to put | Example |
|---|---|---|
| name | Full name | Ramesh Patil |
| phone | +91 phone number (primary key) | +919876543210 |
| email | Email (optional) | ramesh@example.com |
| company | Company / agency (optional) | Patil Properties |
| roles | Comma-separated: `buyer`, `seller`, `tenant`, `landlord`, `broker`, `investor`, `other` | buyer,investor |
| language | `en`, `hi` or `mr` | mr |
| notes | Anything useful | Looking for 3 BHK in Baner |
| tags | Comma-separated. Tag `personal` to exclude from AI | hot,investor |

**Example row:**

```text
Ramesh Patil,+919876543210,ramesh@example.com,Patil Properties,"buyer,investor",mr,Looking for 3BHK in Baner,"hot,investor"
```

If your sheet has separate columns for first/last name, buyer/seller flags, etc., send it as-is and we will map it.


## 4.5 WhatsApp chat exports (optional)

Bring older business chats into the Inbox so they are searchable and can be extracted into properties and requirements. You can skip this and start fresh from go-live.

- **Android:** open the business chat → ⋮ (menu) → **More → Export chat → Without media** → save or share the `.txt` file.
- **iPhone:** open the chat → tap the contact name/header → **Export Chat → Without Media** → save or send the `.txt` file.
- Export **business chats only** — not personal or family chats. One `.txt` file per conversation.
- The app imports up to **300 messages per file**. For longer chats, export in parts or start with the most recent messages.
- Standard WhatsApp export format is expected (e.g. `12/12/26, 10:30 am - Name: message`). Send one export first as a test.
- Importing history creates contacts and conversations and runs extraction; uncertain items go to the review queue. It does not send any messages.


## 4.6 Photos, floor plans and brochures (optional)

- Once the app is installed, property photos can be uploaded directly in a property's **Photos** gallery (JPG, PNG, WebP or GIF; PDF for brochures) and photos received on WhatsApp can be saved to a property from the Inbox. Seller/broker photos sent around a property offer attach automatically; buyer photos stay in the Inbox until you choose **Save to property** or **Add from Inbox** in the gallery.
- Photos, documents and voice notes that customers send on WhatsApp are stored automatically in the Inbox.
- Bulk-loading an existing photo library and linking photos to existing listings in one go is not part of the standard import — share a small sample and we will advise on the best approach for your volume.
- Common formats: JPG, PNG, WebP, PDF. Default upload limit is 25 MB per file.


## 4.7 Volume estimates

| Question | Your answer |
|---|---|
| Approx. active sale listings |  |
| Approx. active rent listings |  |
| Approx. active buyer/tenant requirements |  |
| Approx. contacts in your phonebook / CRM |  |
| WhatsApp customer messages per day |  |
| Voice notes per day |  |
| Phone calls per day (if call tracking is planned) |  |
| People who will use the app |  |
| Where does your data live today? (Excel, CRM, notebooks, WhatsApp) |  |
| Preferred go-live date |  |


## 4.8 Consent and safe sharing

- Please confirm that you own the data or are authorised to share it with us for importing into your app.
- For contacts you message on WhatsApp: confirm they have given permission (opted in) to receive business messages. Do not send purchased lists.
- Include business chats only — leave out personal conversations.
- Share files through a secure link or password-protected archive rather than an open email attachment. We use the data only for this setup.
- Tell us whether you want the seeded demo data removed before go-live. We will clear it and start clean.

| Consent | Your answer |
|---|---|
| Data owner name |  |
| Confirmation that the data may be imported (Yes / No) |  |
| Signature / date |  |


## 4.9 Section 4 checklist

- [ ] 5–10 row sample sent for properties / requirements / contacts
- [ ] Full listings file ready
- [ ] Full requirements file ready
- [ ] Contacts file ready
- [ ] One test WhatsApp chat export sent (optional)
- [ ] Photos / brochures location shared (optional)
- [ ] Volume estimates filled in (Section 4.7)
- [ ] Consent / data-owner details completed (Section 4.8)


# Handover and next steps

You have reached the end of what we need. Here is the short version of how to send it and what happens next.


## What to send back

1. Fill in the **Business profile (3.1)**, **preferences (3.2)** and **people & access** tables.
2. Note the **Section 1** IDs and tick the Section 1 checklist. **Do not write the app secret or access token here** — we will enter them together.
3. Create the **DeepSeek and ElevenLabs** accounts and keys (Section 2); check scopes, balance and voice IDs.
4. Send a **5–10 row sample** of properties, requirements and contacts plus one WhatsApp export. After we confirm the mapping, send the full files.
5. Send the completed guide and files to the person who shared it with you (your implementation contact).
6. Book a **45–60 minute setup session** with the person who has admin access to the laptop and, ideally, your Meta Business admin.


## During the setup session we will

- Install/confirm the app and enter all credentials directly in the app's encrypted **Settings** screen.
- Run **Test LLM / STT / TTS** and **Test WhatsApp**, and verify the Meta webhook together.
- Configure your business profile, locality dictionary and preferences.
- Import sample data and confirm duplicate checks, review queue and matches.
- Set a daily backup and walk you through the first Inbox, property, match and Ask flows.


## After setup

- Meta business verification and display-name review complete → publish the app to Live → switch to the production number.
- Import full data and run UAT on real messages; clear demo data and train the team.
- Go live with a daily backup, secure laptop and named domain.

> **Until live accounts are ready**
>
> The app can run in local demo mode with seeded data so you can evaluate the workflow before Meta, DeepSeek or ElevenLabs accounts are ready. No live customer messages are sent in demo mode.


## Your setup contact

| Role | Name and contact |
|---|---|
| Your implementation contact |  |
| Email / phone |  |
| Preferred setup date & time |  |

**Thank you for your time. We look forward to getting MPK Property Desk live for your team.**

MPK Property Desk · Client Setup Guide · Version 1.0 · 28 December 2026 · Private & Confidential
