# Start a Cloudflare quick tunnel for WhatsApp / Twilio webhooks.
#
#   powershell -ExecutionPolicy Bypass -File scripts\start_tunnel.ps1
#
# The app only allows /api/health and /api/webhooks/* through a public tunnel;
# every other path returns HTTP 403 (see docs/SECURITY.md).  Copy the printed
# https://<random>.trycloudflare.com URL into the app and the provider console.

param(
    [int]$Port = 0
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)

if (-not $Port) {
    $Port = if ($env:MPK_PORT) { [int]$env:MPK_PORT } else { 8787 }
}

$cloudflared = Get-Command cloudflared -ErrorAction SilentlyContinue
if (-not $cloudflared) {
    $portable = Join-Path $root "tools\cloudflared.exe"
    if (Test-Path $portable) {
        $cloudflared = Get-Item $portable
    }
}
if (-not $cloudflared) {
    Write-Host "cloudflared is not installed." -ForegroundColor Red
    Write-Host "Install it once with:" -ForegroundColor Yellow
    Write-Host "    winget install --id Cloudflare.cloudflared" -ForegroundColor White
    Write-Host "or download the portable binary with:" -ForegroundColor Yellow
    Write-Host "    .\.venv\Scripts\python.exe tools\download_cloudflared.py" -ForegroundColor White
    Write-Host "(then run this script again)" -ForegroundColor DarkGray
    exit 1
}

# cloudflared's Go TLS stack cannot always load the Windows root store (some
# machines/antivirus setups). Point it at the certifi bundle used by Python.
$certifi = Join-Path $root ".venv\Lib\site-packages\certifi\cacert.pem"
if (Test-Path $certifi) {
    $env:SSL_CERT_FILE = $certifi
}
$env:TEMP = Join-Path $root "data\tmp"
$env:TMP = $env:TEMP
New-Item -ItemType Directory -Force -Path $env:TEMP | Out-Null

try {
    $health = Invoke-RestMethod "http://127.0.0.1:$Port/api/health" -TimeoutSec 3
    if ($health.status -ne "ok") { throw "unhealthy" }
}
catch {
    Write-Host "The app does not seem to be running on http://127.0.0.1:$Port." -ForegroundColor Red
    Write-Host "Start it first (run.cmd), then run this script again." -ForegroundColor Yellow
    exit 1
}

Write-Host ""
Write-Host "  Starting a public HTTPS tunnel to http://127.0.0.1:$Port ..." -ForegroundColor Cyan
Write-Host "  Only webhook paths are reachable through it; the rest of the app returns 403." -ForegroundColor DarkGray
Write-Host ""
Write-Host "  After the URL appears below:" -ForegroundColor White
Write-Host "   1. Settings -> WhatsApp & calls -> Public base URL = https://<random>.trycloudflare.com"
Write-Host "   2. Meta webhook URL:   https://<random>.trycloudflare.com/api/webhooks/whatsapp"
Write-Host "   3. Twilio voice URL:   https://<random>.trycloudflare.com/api/webhooks/twilio/voice"
Write-Host "      Twilio status URL:  https://<random>.trycloudflare.com/api/webhooks/twilio/status"
Write-Host ""
Write-Host "  Configure the Meta App secret / Twilio auth token in Settings BEFORE using the webhook;"
Write-Host "  unsigned public webhook calls are rejected. Press Ctrl+C here to stop the tunnel." -ForegroundColor DarkGray
Write-Host ""

& $cloudflared.Source tunnel --url "http://127.0.0.1:$Port"
