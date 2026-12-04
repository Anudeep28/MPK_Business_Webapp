# Create/upgrade the database schema and load demo data if the database is empty.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $root

$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    Write-Host "Run setup.ps1 first (virtual environment missing)." -ForegroundColor Red
    exit 1
}

Remove-Item Env:SSL_CERT_FILE -ErrorAction SilentlyContinue
$env:PYTHONPATH = Join-Path $root "backend"
Push-Location backend
try {
    & $python -m app.cli init-db
}
finally { Pop-Location }
