# ==========================================================================
# MPK Property Desk — start the local server and open the browser.
#   double-click run.cmd   (or)   powershell -ExecutionPolicy Bypass -File run.ps1
# ==========================================================================

param(
    [switch]$NoBrowser,
    [int]$Port = 0
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

$venvPython = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    Write-Host "The app is not set up yet. Run setup.ps1 first." -ForegroundColor Red
    exit 1
}

if (-not $Port) {
    $Port = if ($env:MPK_PORT) { [int]$env:MPK_PORT } else { 8787 }
}
$url = "http://127.0.0.1:$Port"

if (-not (Test-Path (Join-Path $root "frontend\dist\index.html"))) {
    Write-Host "Note: the web UI has not been built yet. The API will run, but run setup.ps1 to build the interface." -ForegroundColor Yellow
}

# A stale SSL_CERT_FILE on some Windows machines breaks outbound HTTPS calls
# (DeepSeek / ElevenLabs / Meta). The app uses httpx with its own CA bundle,
# but clearing these for the process avoids surprises.
Remove-Item Env:SSL_CERT_FILE -ErrorAction SilentlyContinue
Remove-Item Env:REQUESTS_CA_BUNDLE -ErrorAction SilentlyContinue

# Reuse a running instance instead of starting a second server.
try {
    $health = Invoke-RestMethod -Uri "$url/api/health" -TimeoutSec 2
    if ($health.status -eq "ok") {
        Write-Host "MPK Property Desk is already running at $url" -ForegroundColor Green
        if (-not $NoBrowser) { Start-Process $url }
        exit 0
    }
}
catch {
    # not running yet - continue
}

$env:PYTHONPATH = Join-Path $root "backend"
if (-not $env:MPK_SEED_DEMO_DATA) { $env:MPK_SEED_DEMO_DATA = "true" }

Write-Host ""
Write-Host "  Starting MPK Property Desk…" -ForegroundColor Green
Write-Host "  URL:   $url" -ForegroundColor White
Write-Host "  API:   $url/api/docs" -ForegroundColor DarkGray
Write-Host "  Stop:  press Ctrl+C in this window" -ForegroundColor DarkGray
Write-Host ""

if (-not $NoBrowser) {
    Start-Job -ScriptBlock {
        param($target)
        for ($i = 0; $i -lt 60; $i++) {
            try {
                $result = Invoke-RestMethod -Uri "$target/api/health" -TimeoutSec 1
                if ($result.status -eq "ok") {
                    Start-Process $target
                    break
                }
            }
            catch { }
            Start-Sleep -Milliseconds 500
        }
    } -ArgumentList $url | Out-Null
}

Push-Location backend
try {
    & $venvPython -m uvicorn app.main:app --host 127.0.0.1 --port $Port
}
finally {
    Pop-Location
    Get-Job | Where-Object { $_.State -eq "Running" } | Stop-Job -ErrorAction SilentlyContinue
    Get-Job | Remove-Job -Force -ErrorAction SilentlyContinue
}
