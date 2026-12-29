# MPK Property Desk — User Guide

A practical guide for the business owner. Written for daily use, not for developers.

---

## 1. Starting the app

1. Double-click **`run.cmd`** on the Desktop (or in the app folder).
2. A black window opens and the browser shows **http://127.0.0.1:8787**.
3. Keep the black window open while you work. Press `Ctrl+C` or close it to stop.

If the browser does not open, type the address manually. If the app was moved or
reinstalled, run `setup.ps1` once first.

The first time, the app loads a **demo workspace** so every screen has data: 45 listings,
buyers, brokers, WhatsApp conversations in English/Hindi/Marathi, calls, pending
replies and deliberate data-quality issues to explore.

When you are ready to start using it for real, reset to an empty database:

1. Close the app (close the black window).
2. Delete the file `data\mpk.sqlite3` (if you use PostgreSQL, create an empty database
   instead), and delete `data\media` if it contains demo files.
3. Set `MPK_SEED_DEMO_DATA=false` in `.env` (copy `.env.example` if `.env` is missing).
4. Start `run.cmd` again — the app starts with an empty, clean workspace.

Keep a backup first if you have already entered real data.

---

## 2. The dashboard (Overview)

What you see:

- **KPI cards** — active listings, new requirements, today's messages and calls, open
  review items, quality score.
- **Needs your attention** — the shortest path to work that is actually pending:
  duplicate reviews, low-confidence extractions, follow-ups due, unanswered buyers.
- **Charts** — listings and messages over the last 7 days, inventory by status,
  top localities.
- **Quality snapshot** — how complete and clean your data is right now.
- **Recent activity** — newest messages, calls, listings and review items.

The dashboard refreshes automatically; the refresh button forces an update.

---

## 3. Inbox

The Inbox is where WhatsApp messages, voice notes and calls land. It is split into two
clearly labelled panes: the **Conversation list** on the left and the **open conversation**
on the right.

- **Top summary** — a slim row of chips shows open conversations, unread messages and
  **N drafts to review**. Click *N drafts to review* to open the **AI reply drafts** drawer
  from anywhere in the Inbox.
- **Left pane — Conversation list.** Choose a chat and it opens on the right (on a phone
  the thread opens full-screen with a back arrow). A coloured count means unread messages.
  Filter by *All / Unread / Open / Archived* or search by name, phone or text. Each row
  shows the customer's name, role, channel and last write time; **Draft ready** marks a
  chat that already has a reply draft waiting.
- **Right pane — Open conversation.** The header shows who you are talking to, unread
  count and the actions *Mark read*, *Archive*, *Contact details* and refresh.

1. **Messages** — blue-grey bubble on the left = message from the customer; green bubble
   on the right = your message. Voice notes show a player plus a transcript (when
   ElevenLabs is connected, or when a test transcript was supplied).
2. Under an inbound message you will see the **AI extraction card**: what the app
   understood — sale or rent, property type, locality, area, price, buyer budget,
   etc. — with a confidence score. If something was created automatically you can jump
   to the property or requirement.
3. **Reply drafting** — the **Reply** box sits at the bottom. Type a reply, or click
   *Generate AI reply* to have the app draft one in the customer's language from your
   business details and the extracted data. Nothing is sent until you press **Send** or
   approve a draft.
   - *Review pending draft* opens this conversation's pending draft in place; edit it,
     then **Approve & send**.
   - **All drafts** — click *N drafts to review* at the top. The **AI reply drafts** drawer
     lists every pending draft with the customer's name; edit, discard, approve, or click
     a name to jump to that conversation.
   - Replies are only sent automatically if you turn off *require approval* in Settings.
4. **Re-extract** — if the AI missed something, edit nothing: click *Re-extract* after
   the message is corrected, or add the property manually.
5. **Details drawer** — phone number, roles, linked listings/requirements, owner notes,
   call history. If a **friend or family member** messages the business number, use
   **Mark as personal** here: the conversation is still stored, but the AI never reads
   those messages and never drafts replies for that contact. The button toggles back to
   *Restore AI processing* at any time.

### Photos and documents from customers

Every inbound photo, PDF and voice note is stored with the conversation — sender,
message and time — so nothing sent by a buyer, seller or broker is lost.

- A **photo message** appears as an image; a PDF/document appears as a file link.
  Under it you will see either **Saved to MPK-P-0015** (already in a property's gallery)
  or a **Save to property** link.
- **Save to property** opens a searchable property picker. Choose the listing and a
  copy is added to its **Photos** gallery; the Inbox original is kept even if you later
  remove it from the property. If the same image is already on that property, the app
  links it instead of creating a duplicate.
- **Seller / broker photos** sent just before or after a property offer are
  **auto-saved** to the property that the offer creates/updates (within about an hour).
  This is controlled by **Settings → WhatsApp & calls → Inbound photos → Auto-save
  inbound photos to the recent property** (on by default).
- **Buyer photos** are not attached automatically (they are often reference images).
  They stay in the Inbox until you choose **Save to property**. The same photo can be
  added to another property later with **Add to another property**.
- A short note under the photo shows which property/properties use it, e.g.
  *Saved to MPK-P-0015 (cover) · Add to another property*.

> Tip: you can import your existing WhatsApp chat exports from **Imports** so the
> history is searchable and extractable too.

### What happens to normal/personal chats?

Every message that reaches the business WhatsApp number is stored in the Inbox —
including greetings, thank-yous and personal chat. That is intentional: the owner
keeps a complete history. However, the AI layer **only turns business messages into
records**, and only business conversations get reply drafts:

- A message recognised as a **property offer** or **buyer requirement** creates a
  property/requirement (or a review item when details are missing).
- A **general chat** ("how are you?", "dinner tonight?") is stored and classified as
  general. No property, buyer requirement or reply draft is created.
- An **enquiry** gets a draft reply only when the extraction is confident and the
  message contains property-related words (flat, BHK, plot, rent, budget, lakh, …).
- Contacts you mark as **personal** (tag `personal`) are stored but never sent to the
  AI and never drafted — use this for friends/family who know the business number.
- Nothing is ever sent automatically: drafts wait for your approval.

Best practice: use a **separate business WhatsApp number** for the API. A number
registered to the WhatsApp Cloud API cannot be used in the normal WhatsApp app, so
your personal chats on your personal number never reach this system at all.

---

## 4. Properties

Your cleaned inventory.

- **Filters**: sale/rent, property type, status, locality, price band, area, and free
  text (title, locality, address, RERA, survey/CTS number, code).
- **Table columns** give you the essentials at a glance: price, ₹/sq ft, size, BHK,
  source contact, verification, quality score.
- **Open a property** to see the full record: configuration, location, legal/land
  details (RERA, 7/12 survey number, CTS, khata, land use), amenities, photos,
  description, provenance (which broker/message it came from) and **data issues**.
- **Verify** a property after you have spoken to the source. Verified records are
  trusted in matching and are marked with a tick.
- **Duplicates**: if the same flat arrives from two brokers, the app shows candidate
  duplicates in the detail view. Open **Merge**, pick the master record, and the app
  merges the fields, keeps history, and closes the duplicate.
- **Add property** manually — anything you enter is normalised the same way as
  messages: price in lakh/crore text is accepted, guntha/acre areas are converted to
  sq ft while keeping the original unit visible.
- **Photos** — the property drawer has a full gallery: a large cover photo, the other
  photos, and attached documents (PDF). **Upload photos** adds several files at once
  (JPG, PNG, WebP, GIF or PDF, up to 25 MB each; 30 photos + 20 documents per property);
  **Add from Inbox** lets you pick from unassigned inbound photos. Click any photo to
  open it, edit its **caption**, **set as cover**, or **remove from property**.
  Removing only affects the property gallery — the original Inbox message stays.
  Photos from merged duplicate listings move to the master property and the app keeps
  one cover. The list shows a small cover thumbnail and the photo count.

**Export** downloads a CSV of the current filtered list for sharing or backup.

---

## 5. Requirements (buyers & tenants)

What buyers are looking for, captured from messages or added manually.

- List by intent (buy/rent), status, locality, budget.
- Each requirement keeps the buyer, budget, localities, BHK, area, urgency, purpose
  and notes, plus the source conversation.
- Open a requirement to see **matches** — listings ranked by an explainable 0–100
  score. Reasons like "Locality match", "Within budget", "3 BHK as requested" tell you
  why.
- **Share** marks a match as shared with the buyer (and is the natural place to start
  the WhatsApp follow-up from Inbox). Mark matches Interested / Rejected / Visited as
  the conversation progresses.
- *Refresh matches* re-runs matching after you add listings or change budgets.

---

## 6. Matches

A single work queue of buyer ↔ listing matches, sorted by score. Filter by status and
minimum score. Share the good ones, reject the bad ones; the property and requirement
records stay linked.

Matching only compares like-for-like: a buy requirement with sale listings (or rent
with rent), and respects budget, locality, BHK, area and property type.

---

## 7. Data quality

This is the "data engineering" screen — the reason your records can be trusted.

- **Quality score** (0–100) combines completeness, validity, uniqueness and freshness.
- **Review queue** — items the app was not confident about: possible duplicates,
  validation problems, low-confidence extractions. Each item has a severity and a
  concrete action; resolve or dismiss it with a note.
- **Duplicates tab** — side-by-side comparison of suspected duplicates. Pick the
  master record and merge. Everything is audited and reversible in the audit log.
- **Integrity issues tab** — missing price, missing area, price far outside the Pune
  locality benchmark, pincode/locality mismatch, malformed RERA ID, impossible BHK/area
  combinations, missing survey number on land, and similar rules.
- **Runs tab** — history of scans and their findings.

**Run scan** re-checks the whole database. It is safe to run any time. You can ask it
to auto-merge only when confidence is very high (off by default; recommended off until
you trust the rules).

The locality price bands used for sanity checks live in **Settings → Localities** —
edit them with your own market knowledge (₹ per sq ft by locality).

---

## 8. Ask your data (Text-to-SQL)

Ask questions in plain English; the app writes the SQL, runs it safely and shows the
answer.

Examples:

- "How many active listings in Kothrud?"
- "Average price per sq ft by locality for sale flats"
- "Which buyers have a budget above 1.5 crore?"
- "Show me the 10 newest listings"
- "How many calls did we receive this week?"
- "Which brokers have sent the most listings?"
- "List pending review items by severity"

The answer shows the SQL used, a table and (where useful) a chart. Copy the SQL or
download the results as CSV. Saved queries keep your regular reports one click away.

**Read mode** is the default and cannot change data: only a single `SELECT` against
approved tables is allowed, results are limited, and the query runs read-only with a
time limit.

**Change data mode** ("add a 2 BHK in Baner for 1.2 crore", "mark property MPK-P-00042
as sold") produces a *plan*: the app shows exactly what it will do, asks you to confirm,
then applies it. Changes are parameterised, validated and written to the audit log.

If no LLM key is configured, Ask still answers a set of common questions using rules
and clearly labels the answer as rules-based. Connect DeepSeek in Settings for full
natural-language coverage.

---

## 9. Test console (no live WhatsApp needed)

Use this to learn the app or to demo it to someone:

- **WhatsApp message** — paste a message as if a broker/buyer sent it, press Send.
  You will see the extraction result, what was created, duplicates found, matching
  results and the drafted reply.
- **Photo message** — upload a photo (JPG/PNG/WebP/GIF), with optional caption and
  sender. With a property-describing caption it creates/updates the property and
  auto-saves the photo to its gallery; with an empty caption it waits in the Inbox
  and appears under **Add from Inbox**. This is the easiest way to try the inbound
  photo workflow without live WhatsApp.
- **Voice note** — upload an audio file. If ElevenLabs is not connected, paste what the
  caller said in the transcript box; the rest of the pipeline runs identically.
- **Phone call** — paste a call transcript with a duration and outcome; the app creates
  the call record, summary and any extracted property/requirement.
- **Samples** gives you realistic English/Hindi/Marathi messages to try.
- **Reset simulator data** clears only records created through the test console.

This is also the quickest way to check your AI setup after pasting API keys.

---

## 10. Imports

Bring your existing records in:

- **Properties CSV**, **Contacts CSV**, **Requirements CSV** — download the template,
  fill it, upload. Column names are matched flexibly (price / expected price / rate,
  area / carpet / built-up, bhk / bedrooms, etc.). Rows that fail validation are
  listed with reasons; nothing is lost.
- **WhatsApp chat export** — in WhatsApp use *Chat → More → Export chat → Without media*
  and upload the `.txt`. The app creates contacts, conversations and messages, and runs
  extraction on the inbound messages (limited to 300 messages per import).

Imported data goes through the same cleaning, dedupe and review pipeline.

### Website enquiry form

If the business website has a contact form, point it at the app's public endpoint
`POST /api/public/enquiry` (Settings → WhatsApp & calls shows the exact URL and an on/off
switch). Enquiries arrive in the Inbox as a **website** conversation with a contact tagged
`website`, and go through the same extraction/matching/AI-draft flow. The endpoint is
rate-limited (5 per IP per 10 minutes), honeypot-protected, and never exposes CRM data.
A ready-to-paste HTML/fetch example is in [WEBSITE_FORM.md](WEBSITE_FORM.md).

---

## 11. Settings

- **Business** — name, tagline, city, owner contact, languages you reply in.
- **AI & voice** — DeepSeek key/model, ElevenLabs key/voices, thresholds, whether
  replies need your approval, and the optional **“Skip AI for obvious personal chat”**
  switch. When enabled, messages with no property keywords, Pune locality or price/area
  pattern are stored as general chat without calling the LLM (existing sellers/buyers are
  always processed). *Test* buttons confirm a key works.
- **WhatsApp & calls** — Meta WhatsApp Cloud API credentials and webhook URLs, Twilio
  credentials, call greetings in English/Hindi/Marathi.
- **Data quality** — thresholds for duplicate review/auto-merge, matching minimum
  score, price-sanity tolerance; run a scan from here too.
- **Localities** — Pune locality names, aliases, pincodes and price bands.
- **System** — version, database, table counts, disk space, backup button.

Keys are stored encrypted on this laptop and are never displayed again after saving.
You can also paste them into `.env` if you prefer file-based configuration.

---

## 12. Daily routine that works well

1. Morning: **Overview** → clear *Needs your attention*.
2. **Inbox** → answer new enquiries; approve drafted replies; re-extract anything that
   looks off.
3. **Properties** → verify new listings you have confirmed by phone; merge duplicates
   from the same property.
4. **Requirements → Matches** → share new matches with buyers.
5. Once a day: **Data quality → Run scan**, resolve the queue.
6. Weekly: **Ask your data** for "listings added this week", "average price by locality",
   "top brokers by listings"; **Export CSV** if you need a sheet.

---

## 13. Backups and moving to a new laptop

- **Settings → System → Backup** writes a dated backup into `data/backups/`.
- To move: install the app on the new laptop (`setup.ps1`), copy the old `data\` folder
  (and your `.env`) over, then restore the database backup if needed.
- Do not delete `data\.secret.key` — without it previously saved API keys cannot be
  decrypted (you would simply re-enter them).

---

## 14. When something looks wrong

| Symptom | What to do |
|---|---|
| "Cannot reach the local server" | The black window was closed or crashed. Start `run.cmd` again; read the error in the window. |
| Page is blank after an update | Run `setup.ps1` again (it rebuilds the UI). |
| AI extraction returns nothing | No API key, or key invalid: Settings → AI & voice → Test. The rules extractor still handles common messages. |
| Duplicate not detected | Prices/areas differ a lot or locality names differ. Edit the record, or merge manually from the property drawer. |
| Ask returns a rules-based answer | No LLM key configured (Settings) — expected in offline mode. |
| WhatsApp messages do not arrive | Webhook tunnel is down or credentials are wrong: Settings shows the exact URL to use and a *Test* button; logs are in `data/logs/app.log`. |
