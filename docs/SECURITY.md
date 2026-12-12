# Security model

MPK Property Desk is a **single-user, local-first** application. It is designed to run on
the business owner's own Windows laptop and to be reachable only from that machine. This
document explains what is protected, how, and what you must do before exposing the app to
the internet for WhatsApp/Twilio webhooks.

## 1. Assets and threat model

| Asset | Where it lives | Primary risks |
|---|---|---|
| Customer data (contacts, messages, transcripts, calls, listings, requirements) | Local database (`data/mpk.sqlite3` or PostgreSQL) + `data/media/` | Laptop theft/malware, accidental public tunnel, backups left unencrypted |
| API keys (DeepSeek, ElevenLabs, Meta, Twilio) | Encrypted in the local DB (Settings) or plaintext in `.env` | Committing `.env`, sharing screenshots, laptop compromise |
| WhatsApp/Twilio webhook endpoint | Public HTTPS through a tunnel when live messaging is enabled | forged inbound messages, message injection, denial of service |
| Text-to-SQL | Local API + read-only DB role | prompt injection → data exfiltration or writes |
| Generated replies | Approved by the owner in the Inbox | accidental/unauthorised outbound messages |

Out of scope for this app (rely on the operating system): disk encryption, malware
protection, physical access, laptop account security, network firewalls.

## 2. What the app enforces

### 2.1 Network exposure — local only by default
- The server binds `127.0.0.1:8787`. Nothing on the LAN/internet can reach it unless you
  (or a tunnel) forward traffic to it.
- A global middleware inspects every request from a non-loopback client (using
  `X-Forwarded-For`, which tunnels set). Only these are public:
  - `GET /api/health`
  - `/api/webhooks/*` (Meta/Twilio callbacks, which authenticate themselves)
  - `POST /api/public/enquiry` (website lead form: honeypot, strict validation,
    5 requests/IP/10 minutes, returns no data, can be disabled in Settings)
- **Everything else returns HTTP 403**: `/api/properties`, `/api/contacts`,
  `/api/settings`, `/api/ask`, `/api/quality`, `/media/*` (customer photos/voice notes),
  `/api/docs`, and the UI itself.
- Remote API automation is possible only by setting `MPK_ACCESS_TOKEN` in `.env` and
  sending `X-API-Token`. The browser UI stays local; use a VPN/remote desktop if you need
  it from another device.

### 2.2 Webhooks — signature verified and fail-closed
- Meta requests are validated with `X-Hub-Signature-256` using the **Meta App secret**
  (HMAC-SHA256 over the raw body). The verification handshake requires your
  **verify token**.
- Twilio requests are validated with `X-Twilio-Signature` (HMAC-SHA1) using the
  **Twilio auth token**.
- If the corresponding secret is **not configured**, public (tunnelled) webhook calls are
  rejected with HTTP 403. This prevents anyone from injecting fake messages while you are
  still setting things up.
- Webhook deliveries are de-duplicated by an event key (`webhook_events` table), so
  provider retries cannot create duplicate messages.
- Raw webhook payloads are stored for replay/debugging; trim them periodically if you
  care about disk usage.

### 2.3 API keys
- Keys entered in **Settings** are encrypted at rest with Fernet (AES-128-CBC + HMAC); the
  encryption key lives in `data/.secret.key` with restrictive permissions (best effort on
  Windows).
- `GET /api/settings` never returns secret values — only "configured" flags, source
  (`environment`/`database`) and a masked hint such as `sk-b...9c5`.
- Keys are used only server-side, sent to providers over HTTPS, and never included in HTML,
  JS bundles, logs or error messages.
- `.env` values are supported for IT-managed setups; `.env` is git-ignored. **Never put
  secrets in `.env.example`** (tracked template) or in screenshots.
- Rotate a key immediately if it appears in a shared file, chat, screenshot or commit.

### 2.4 Data access and input handling
- **SQL injection**: all ORM queries are parameterised. The Text-to-SQL feature parses
  generated SQL with sqlglot and accepts exactly one `SELECT` against an allow-list of
  tables/functions, forces a `LIMIT`, and executes in a read-only session; a dedicated
  PostgreSQL read-only role is supported. Write requests are validated, previewed and
  applied as parameterised operations after explicit confirmation.
- **XSS**: React escapes data by default; the app never uses `dangerouslySetInnerHTML` for
  customer content. A strict Content-Security-Policy is applied to the UI
  (`default-src 'self'`, no inline scripts, no framing).
- **CSRF**: there are no authentication cookies; every mutating call is JSON and
  same-origin. If you add login cookies later, add CSRF protection.
- **Uploads**: size limit (`MPK_MAX_UPLOAD_MB`, default 25 MB), stored under
  `data/media/` with random names, path traversal rejected, served read-only.
- **Headers**: `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`,
  `Referrer-Policy: no-referrer`, `Permissions-Policy` (no camera/mic/geo).
- **CORS**: limited to the local Vite dev origins by default.
- **Audit trail**: property/requirement/contact edits, merges, reviews and AI-driven
  writes are recorded in `audit_log`; every extraction and SQL attempt is logged.

### 2.5 AI data flow
- Message text (and call transcripts / voice audio for STT) is sent to DeepSeek or
  ElevenLabs when those providers are configured. That is the only outbound data flow, and
  only for the specific operation.
- With no keys, a local rules extractor is used and **nothing leaves the laptop**.
- The local-AI roadmap (`docs/ROADMAP_LOCAL_AI.md`) removes the remaining cloud dependency
  for STT/TTS/LLM when you are ready.

## 3. Exposing webhooks safely

You need a public HTTPS URL only for Meta/Twilio to reach the app. The app-level middleware
above makes a plain tunnel safe for that purpose: non-webhook paths return 403.

### Option A — quick tunnel (simplest)

```powershell
winget install --id Cloudflare.cloudflared
powershell -ExecutionPolicy Bypass -File scripts\start_tunnel.ps1
```

Copy the printed `https://<random>.trycloudflare.com` URL into:

- **Settings → WhatsApp & calls → Public base URL**
- Meta webhook: `https://<random>.trycloudflare.com/api/webhooks/whatsapp`
- Twilio voice: `https://<random>.trycloudflare.com/api/webhooks/twilio/voice`

The random URL changes every time the tunnel restarts; update Meta/Twilio when it does.
Before enabling the tunnel, configure the **Meta App secret / verify token** (or Twilio auth
token) in Settings — webhook calls are refused until the matching secret is present.

### Option B — named Cloudflare Tunnel with a path allow-list (best)

If you have a domain on Cloudflare, create a named tunnel and only route webhook paths to
the app; everything else gets a 404 at the edge. Example config:
`scripts/cloudflared-config.example.yml`. This is defence in depth on top of the
application middleware.

### Rules of thumb

1. Keep the tunnel **off** when you are not actively testing/receiving messages.
2. Use a long random `MPK_VERIFY_TOKEN` (Meta) and let Meta generate the app secret.
3. Never expose port 8787 directly on the router/firewall.
4. Re-check the tunnel URL after every restart (quick tunnels are random).
5. If you suspect exposure: stop the tunnel, rotate provider tokens/keys, review
   `webhook_events` and `audit_log`, restore a backup if data was tampered with.

## 4. Encryption, backups and the laptop

- The database is **not encrypted at rest** by the app. Enable **BitLocker** on the laptop
  (recommended) and keep Windows account credentials strong.
- Backups (`data/backups/`) contain the same data in plaintext; store them on an encrypted
  drive or in an encrypted archive, and test a restore.
- `data/.secret.key` decrypts stored integration keys. If it is lost, simply re-enter the
  keys in Settings; if it leaks together with the database, treat the stored keys as
  compromised.
- Do not sync `data/` or `.env` to unencrypted cloud folders.

## 5. Deliberate limitations (documented, not bugs)

- No login screen, MFA or per-user permissions — it is a one-owner desktop app.
- No rate limiting on webhook endpoints beyond provider signature checks and de-duplication;
  Meta/Twilio retries are expected. A public webhook URL could be spammed, but payloads
  without valid signatures are rejected.
- No virus scanning of uploaded documents/images.
- Text-to-SQL reads are restricted, but the LLM provider still sees the generated SQL and
  your question; avoid putting secrets in questions.
- AI replies are never sent automatically; they require approval in the Inbox.

## 6. Pre-go-live security checklist

- [ ] Laptop user account has a password and BitLocker is on.
- [ ] No API keys in `.env.example`, git history, screenshots or chat. (`git log -p` check)
- [ ] Keys are either in Settings (encrypted DB) or in `.env` (git-ignored, ACL-restricted).
- [ ] Keys rotated after any accidental exposure.
- [ ] Meta App secret + verify token (or Twilio auth token) configured **before** opening
      a tunnel; webhook test shows signature verification working.
- [ ] Tunnel started only when needed; URL updated in Meta/Twilio after restarts.
- [ ] Remote data access is blocked: from another network, opening the tunnel root returns
      HTTP 403 (`remote_access_disabled`).
- [ ] `MPK_ACCESS_TOKEN` set only if you need remote API automation.
- [ ] Daily backups configured and a restore has been tested.
- [ ] If remote UI access is needed, use a VPN/Cloudflare Access or remote desktop — not an
      open tunnel.
