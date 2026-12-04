# Create a dated database backup in data/backups and keep the last 14.
# Intended for Windows Task Scheduler (run daily) or manual use.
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
    & $python -m app.cli backup
    $exitCode = $LASTEXITCODE
}
finally { Pop-Location }
if ($exitCode -ne 0) { exit $exitCode }

$backupDir = Join-Path $root "data\backups"
$keep = 14
$files = Get-ChildItem $backupDir -File | Sort-Object LastWriteTime -Descending
if ($files.Count -gt $keep) {
    $files | Select-Object -Skip $keep | ForEach-Object {
        Write-Host "Removing old backup $($_.Name)" -ForegroundColor DarkGray
        Remove-Item $_.FullName -Force
    }
}
Write-Host "Backup complete. Files kept: $([Math]::Min($files.Count, $keep))" -ForegroundColor Green
