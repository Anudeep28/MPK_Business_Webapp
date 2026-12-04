# ==========================================================================
# MPK Property Desk — one-time setup for the client laptop.
#
#   powershell -ExecutionPolicy Bypass -File setup.ps1
#
# Installs Python dependencies, builds the web UI, optionally sets up
# PostgreSQL, creates the database schema and loads demo data.
# Re-running is safe: every step is skipped when it is already done.
# ==========================================================================

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

function Step($text) { Write-Host ""; Write-Host "== $text" -ForegroundColor Cyan }
function Info($text) { Write-Host "   $text" -ForegroundColor DarkGray }
function Ok($text) { Write-Host "   $text" -ForegroundColor Green }
function Warn($text) { Write-Host "   $text" -ForegroundColor Yellow }

Write-Host ""
Write-Host "  MPK Property Desk - setup" -ForegroundColor Green
Write-Host "  WhatsApp + calls + AI + clean property data, running on this laptop." -ForegroundColor DarkGray

# ----------------------------------------------------------------- python
Step "Checking Python"
$pythonExe = $null
$candidates = @(
    (Join-Path $root ".venv\Scripts\python.exe"),
    (Get-Command python -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty Source),
    (Get-Command python3 -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty Source)
)
foreach ($candidate in $candidates) {
    if ($candidate -and (Test-Path $candidate)) {
        $version = & $candidate -c "import sys; print('.'.join(map(str, sys.version_info[:2])))" 2>&1
        if ($LASTEXITCODE -eq 0 -and [version]$version -ge [version]"3.10") {
            $pythonExe = $candidate
            break
        }
    }
}
if (-not $pythonExe) {
    $py = Get-Command py -ErrorAction SilentlyContinue
    if ($py) {
        $version = & py -3 -c "import sys; print('.'.join(map(str, sys.version_info[:2])))" 2>&1
        if ($LASTEXITCODE -eq 0 -and [version]$version -ge [version]"3.10") { $pythonExe = (Get-Command py).Source }
    }
}
if (-not $pythonExe) {
    Write-Host "Python 3.10+ was not found." -ForegroundColor Red
    Write-Host "Install it from https://www.python.org/downloads/windows/ (tick 'Add python.exe to PATH') and re-run setup.ps1." -ForegroundColor Yellow
    exit 1
}
Ok "Python: $pythonExe"

$venvPython = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    Step "Creating Python virtual environment (.venv)"
    & $pythonExe -m venv .venv
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $venvPython)) {
        Write-Host "Could not create the virtual environment." -ForegroundColor Red
        exit 1
    }
    Ok "Created .venv"
}
else {
    Ok "Virtual environment already exists"
}

# Some Windows machines have a stale SSL_CERT_FILE pointing at a deleted
# certificate bundle; that breaks pip and outbound HTTPS. Point it at the
# bundle vendored inside pip for this session.
$cert = & $venvPython -c "import pip._vendor.certifi as c; print(c.where())" 2>$null
if ($cert) {
    $certPath = ($cert | Select-Object -Last 1).Trim()
    if (Test-Path $certPath) {
        $env:PIP_CERT = $certPath
        $env:SSL_CERT_FILE = $certPath
        $env:REQUESTS_CA_BUNDLE = $certPath
        Info "Using certificate bundle: $certPath"
    }
}

Step "Installing Python dependencies"
& $venvPython -m pip install --disable-pip-version-check --no-cache-dir --timeout 30 --retries 2 --progress-bar off -r backend\requirements.txt
if ($LASTEXITCODE -ne 0) {
    Write-Host "Python dependency installation failed. Check the network connection and re-run." -ForegroundColor Red
    exit 1
}
Ok "Python packages installed"

# ------------------------------------------------------------------ node
Step "Building the web interface"
$node = Get-Command node -ErrorAction SilentlyContinue
$npm = Get-Command npm -ErrorAction SilentlyContinue
$uiBuilt = Test-Path (Join-Path $root "frontend\dist\index.html")
if ($node -and $npm) {
    $env:npm_config_cache = Join-Path $root ".npm-cache"
    Push-Location frontend
    try {
        if (-not (Test-Path "node_modules\vite")) {
            Info "Installing frontend packages (first run, may take a few minutes)…"
            & npm install --no-audit --no-fund --loglevel=error
            if ($LASTEXITCODE -ne 0) { Warn "npm install failed - keeping the existing UI build if any" }
        }
        if (Test-Path "node_modules\vite") {
            Info "Building the UI…"
            & npm run build
            if ($LASTEXITCODE -eq 0) { Ok "Web interface built (frontend\dist)" }
            else { Warn "UI build failed - the API will still run; check the error above" }
        }
    }
    finally { Pop-Location }
}
elseif ($uiBuilt) {
    Warn "Node.js not found - using the pre-built web interface"
}
else {
    Warn "Node.js/npm not found and no pre-built UI. Install Node.js 18+ from https://nodejs.org and re-run setup."
}

# -------------------------------------------------------------------- env
Step "Configuration"
$envPath = Join-Path $root ".env"
if (-not (Test-Path $envPath)) {
    if (Test-Path ".env.example") {
        Copy-Item ".env.example" $envPath
        Ok "Created .env from .env.example"
    }
    else {
        Set-Content -Path $envPath -Value "MPK_SEED_DEMO_DATA=true`n" -Encoding UTF8
        Ok "Created a minimal .env"
    }
}
else {
    Ok ".env already exists"
}

$currentDb = ""
foreach ($line in Get-Content $envPath) {
    if ($line -match "^\s*MPK_DATABASE_URL=\s*(.+)\s*$") { $currentDb = $matches[1].Trim() }
}
if (-not $currentDb) {
    Write-Host ""
    Write-Host "   Database: use PostgreSQL (recommended) or the built-in SQLite file?" -ForegroundColor White
    $answer = Read-Host "   Set up PostgreSQL now? [Y/n]"
    if ($answer -notmatch "^(n|no)$") {
        & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $root "scripts\setup_postgres.ps1")
        if ($LASTEXITCODE -ne 0) {
            Warn "PostgreSQL setup did not finish - the app will use SQLite instead (you can re-run scripts\setup_postgres.ps1 later)."
        }
        # Re-read .env because setup_postgres.ps1 writes the connection URL.
        $currentDb = ""
        foreach ($line in Get-Content $envPath) {
            if ($line -match "^\s*MPK_DATABASE_URL=\s*(.+)\s*$") { $currentDb = $matches[1].Trim() }
        }
    }
    else {
        Info "Using SQLite (data\mpk.sqlite3). You can switch to PostgreSQL later via scripts\setup_postgres.ps1."
    }
}
if ($currentDb) {
    $safeUrl = $currentDb
    if ($safeUrl -match "://([^:]+):[^@]+@") { $safeUrl = $safeUrl -replace "://([^:]+):[^@]+@", "://`$1:****@" }
    Ok "Database: $safeUrl"
}

# --------------------------------------------------------------- database
Step "Preparing the database"
$env:PYTHONPATH = Join-Path $root "backend"
Push-Location backend
try {
    & $venvPython -m app.cli init-db
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Database initialisation failed. See the error above." -ForegroundColor Red
        Write-Host "If you chose PostgreSQL, check the password/port in .env, or set MPK_DATABASE_URL empty to use SQLite." -ForegroundColor Yellow
        exit 1
    }
}
finally { Pop-Location }

# ------------------------------------------------------------------ done
Write-Host ""
Write-Host "==============================================================" -ForegroundColor Green
Write-Host " Setup complete." -ForegroundColor Green
Write-Host ""
Write-Host " Start the app:      double-click run.cmd" -ForegroundColor White
Write-Host "                     (or: powershell -ExecutionPolicy Bypass -File run.ps1)"
Write-Host " Then open:          http://127.0.0.1:8787" -ForegroundColor White
Write-Host ""
Write-Host " First things to do in the app:" -ForegroundColor DarkGray
Write-Host "   1. Test console - send a sample WhatsApp message and watch AI extraction."
Write-Host "   2. Settings - paste your DeepSeek + ElevenLabs keys (optional; rules mode works without)."
Write-Host "   3. Settings - connect WhatsApp / Twilio for live conversations."
Write-Host "   4. Imports - bring in existing sheets or chat exports."
Write-Host "==============================================================" -ForegroundColor Green
