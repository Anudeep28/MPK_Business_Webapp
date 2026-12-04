# Run the backend test suite against an isolated SQLite database.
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
$env:MPK_SEED_DEMO_DATA = "false"
$env:MPK_DATABASE_URL = "sqlite:///" + ((Join-Path $env:TEMP "mpk_pytest.sqlite3").Replace("\", "/"))

Push-Location backend
try {
    & $python -m pytest -q @args
    exit $LASTEXITCODE
}
finally { Pop-Location }
