# Build the React UI into frontend/dist (served by FastAPI in production).
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location (Join-Path $root "frontend")

$env:npm_config_cache = Join-Path $root ".npm-cache"
if (-not (Test-Path "node_modules\vite")) {
    Write-Host "Installing frontend packages…" -ForegroundColor Cyan
    & npm install --no-audit --no-fund --loglevel=error
}
Write-Host "Building…" -ForegroundColor Cyan
& npm run build
if ($LASTEXITCODE -eq 0) {
    Write-Host "UI built: frontend\dist" -ForegroundColor Green
}
else {
    Write-Host "Build failed." -ForegroundColor Red
    exit $LASTEXITCODE
}
