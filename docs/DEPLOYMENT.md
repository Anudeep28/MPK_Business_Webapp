# Deployment & Operations Guide

How to install, run, secure and maintain MPK Property Desk on the client's Windows
laptop. The app is designed for a **single-user, local-first** installation.

---

## 1. Prerequisites

| Component | Version | Notes |
|---|---|---|
| Windows | 10/11 (64-bit) | Tested on Windows 11 |
| Python | 3.10 – 3.13 | Must be on `PATH` (or installed via `py`) |
| Node.js | 18+ (LTS) | Only needed to build the UI; `npm` included |
| PostgreSQL | 14+ | Recommended for production. SQLite works without it |
| Browser | Edge / Chrome | Any modern browser |

Disk: ~1.5 GB for the Python venv + node build; data grows slowly (text + media).
RAM: 4 GB is enough; AI runs in the cloud (or later, locally).

Optional accounts: Meta WhatsApp Cloud API (business verification), Twilio (calls /
WhatsApp), DeepSeek, ElevenLabs. None are required to install and demo the app.

---

## 2. First installation

```powershell
cd C:\path\to\MPK_Business_Agent
powershell -ExecutionPolicy Bypass -File setup.ps1
```

`setup.ps1` performs these steps and is safe to re-run:

1. creates `.venv` and installs `backend/requirements.txt`;
2. runs `npm install` + `npm run build` in `frontend/` (UI → `frontend/dist`);
3. copies `.env.example` → `.env` on first run;
4. asks whether to configure PostgreSQL:
   - **Yes** → runs `scripts/setup_postgres.ps1` (creates `mpk_app`, `mpk_ro`, the
     `mpk_property` database and writes the URLs into `.env`);
   - **No** → uses SQLite at `data/mpk.sqlite3`;
5. creates the schema and seeds demo data on an empty database.

### Certificate note (important on some machines)

A stale user-level `SSL_CERT_FILE` environment variable pointing at a deleted
`certifi` bundle breaks pip and other tools. `setup.ps1` overrides it for its own
session; if you ever see TLS errors from Python tooling, either remove that user
environment variable or point it at a valid bundle:

```powershell
[Environment]::SetEnvironmentVariable("SSL_CERT_FILE", $null, "User")
```

The running app uses `httpx` with its own CA bundle, so AI/provider calls are unaffected.

---

## 3. PostgreSQL setup (recommended)

Run `scripts/setup_postgres.ps1` (also invoked by `setup.ps1`). It asks for:

- host (default `127.0.0.1`), port (default `5433` — **check your install**; the
  standard is 5432), super-user name/password;
- new passwords for the application role `mpk_app` and the read-only role `mpk_ro`.

It then creates the database and writes to `.env`:

```
MPK_DATABASE_URL=postgresql+psycopg://mpk_app:...@127.0.0.1:5433/mpk_property
MPK_DATABASE_READONLY_URL=postgresql+psycopg://mpk_ro:...@127.0.0.1:5433/mpk_property
```

The read-only URL is used by **Ask your data** so generated SQL cannot write even if a
guardrail were bypassed. If you skip it, the app still enforces read-only at the
transaction level.

### Manual database setup

```sql
CREATE ROLE mpk_app LOGIN PASSWORD 'choose-a-strong-password';
CREATE DATABASE mpk_property OWNER mpk_app;
CREATE ROLE mpk_ro LOGIN PASSWORD 'another-strong-password';
GRANT CONNECT ON DATABASE mpk_property TO mpk_ro;
```

Then, connected to `mpk_property` as `mpk_app` (or run after the app creates tables):

```sql
GRANT USAGE ON SCHEMA public TO mpk_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO mpk_ro;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO mpk_ro;
```

Finally run `scripts/init_db.ps1` (or `python -m app.cli init-db` from `backend/`).

### Switching SQLite → PostgreSQL later

1. Set up PostgreSQL as above (the app can start empty).
2. Start the app with the PostgreSQL URL and run the **Imports** for your CSVs, or use
   `pg_dump`/`pg_restore` from a previous installation.
3. Keep the old `data/` folder until you have verified the new database.

---

## 4. Running

```powershell
.\run.cmd
# or
powershell -ExecutionPolicy Bypass -File run.ps1          # opens browser
powershell -ExecutionPolicy Bypass -File run.ps1 -NoBrowser
```

- URL: <http://127.0.0.1:8787>
- API documentation: <http://127.0.0.1:8787/api/docs>
- Logs: `data/logs/app.log` (rotating is not automatic yet; trim if large)
- The server binds to `127.0.0.1` only. Do not expose port 8787 to the internet; use
  a tunnel for webhooks (next section).

### Auto-start at login (optional)

Create a shortcut to `run.cmd` in:

```
%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup
```

Or use Task Scheduler → *Create Task* → trigger *At log on* → action
`powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Minimized -File "C:\path\to\run.ps1"`.

### Webhooks (WhatsApp / Twilio)

Meta and Twilio must reach the app over **public HTTPS**. The app stays on localhost;
run a tunnel beside it:

```powershell
# Cloudflare Tunnel (recommended, free)
winget install --id Cloudflare.cloudflared
cloudflared tunnel --url http://127.0.0.1:8787
```

or `ngrok http 8787`. Copy the public URL into **Settings → WhatsApp & calls →
Public base URL**, then paste the webhook URLs shown there into the Meta/Twilio
consoles. Keep the tunnel running while you need live messaging; inbound messages that
arrive while the tunnel is down are retried by Meta/Twilio for a while.

Verify signatures are enforced when you set the Meta app secret / Twilio auth token.

---

## 5. Backups

- **In-app**: Settings → System → *Backup now* → writes a dated file into `data/backups/`
  (SQLite file copy, or `pg_dump --clean` for PostgreSQL).
- **Automated**: Task Scheduler daily action running
  `powershell -File scripts\backup.ps1` (see that script), or use Windows Server Backup /
  a synced folder.
- **What to back up**: the database, `data/media/` (WhatsApp images, voice notes,
  recordings) and `data/.secret.key` (encryption key for API keys).
- Test a restore at least once: stop the app, replace the database file (SQLite) or
  `psql -f backup.sql` (PostgreSQL), start the app.

---

## 6. Updating the app

1. Stop the app (close the server window).
2. Replace the project files with the new version (keep `data/` and `.env`).
3. Run `setup.ps1` — it reinstalls dependencies, rebuilds the UI, and applies schema
   changes (the app creates any new tables/columns on startup; a database migration
   system will be added once the schema stabilises).
4. Start `run.cmd` and verify the Overview loads.

---

## 7. Security checklist

- [ ] App bound to `127.0.0.1` (default).
- [ ] Windows account has a password; BitLocker enabled on the laptop.
- [ ] `.env` and `data/` not shared or cloud-synced unencrypted.
- [ ] API keys entered through Settings (encrypted) or `.env`, never in chat/email.
- [ ] If remote API access is needed, set `MPK_ACCESS_TOKEN` and pass `X-API-Token`.
- [ ] Keep the tunnel off when not needed; rotate tokens if a laptop is lost.
- [ ] Backups stored somewhere safe and tested.

---

## 8. Troubleshooting

| Problem | Cause / fix |
|---|---|
| `python` opens Microsoft Store | Python is not installed; install from python.org and tick *Add to PATH* |
| `setup.ps1` blocked | Use `powershell -ExecutionPolicy Bypass -File setup.ps1` |
| pip TLS / certificate errors | Stale `SSL_CERT_FILE` — see §2; or run `python -m pip install --cert <certifi path>` |
| npm install fails with EPERM | Antivirus locking `node_modules`; retry, exclude the folder from real-time scanning |
| Port 8787 already in use | Another instance is running (it will be reused), or set `MPK_PORT=8790` and open that port |
| Database connection refused | Wrong port/password in `.env`; service stopped (`Get-Service postgresql*`); test with `psql` |
| `column ... does not exist` after update | The app adds new tables/columns on startup; restart it. If it persists, back up and re-run `init_db` |
| WhatsApp test message fails | Check token expiry in Meta, phone number ID, and that the recipient is in the allowed test list / has messaged you in the last 24h (templates are needed outside the window) |
| Voice calls do not connect | Twilio number must be voice-capable and verified; webhook URL must be public HTTPS |
| DeepSeek `401` | Key wrong/expired or insufficient balance — Settings → Test |
| UI shows old version | Hard-refresh (`Ctrl+F5`); rerun `scripts\build_ui.ps1` |

Logs: `data/logs/app.log`, plus the server window output. Include the relevant lines
when asking for support.
