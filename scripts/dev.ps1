# ==========================================================================
# Developer mode: FastAPI on :8787 + Vite dev server on :5173 (hot reload).
#   powershell -ExecutionPolicy Bypass -File scripts\dev.ps1
# ==========================================================================
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $root

$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    Write-Host "Run setup.ps1 first." -ForegroundColor Red
    exit 1
}

Remove-Item Env:SSL_CERT_FILE -ErrorAction SilentlyContinue
$env:PYTHONPATH = Join-Path $root "backend"
$env:npm_config_cache = Join-Path $root ".npm-cache"

Write-Host "Starting backend on http://127.0.0.1:8787 …" -ForegroundColor Green
$backend = Start-Process -FilePath $python `
    -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8787", "--reload" `
    -WorkingDirectory (Join-Path $root "backend") -PassThru
Start-Sleep -Seconds 2

Push-Location frontend
try {
    Write-Host "Starting Vite dev server on http://localhost:5173 …" -ForegroundColor Green
    & npm run dev
}
finally {
    Pop-Location
    if ($backend -and -not $backend.HasExited) {
        Write-Host "Stopping backend …"
        Stop-Process -Id $backend.Id -ErrorAction SilentlyContinue
    }
}
