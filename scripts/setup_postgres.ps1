# PostgreSQL setup for MPK Property Desk
# Creates:
#   * application role  mpk_app  (owner of the database)
#   * database          mpk_property
#   * read-only role    mpk_ro   (used by the Text-to-SQL feature)
# and writes the connection URLs into .env.
#
# Usage:  powershell -ExecutionPolicy Bypass -File scripts\setup_postgres.ps1
# The script asks for the PostgreSQL super-user password (usually `postgres`).

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $root

function Find-Psql {
    $cmd = Get-Command psql.exe -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $candidates = Get-ChildItem "C:\Program Files\PostgreSQL" -Directory -ErrorAction SilentlyContinue |
        Sort-Object Name -Descending
    foreach ($dir in $candidates) {
        $path = Join-Path $dir.FullName "bin\psql.exe"
        if (Test-Path $path) { return $path }
    }
    return $null
}

function Read-Default($prompt, $default) {
    $answer = Read-Host "$prompt [$default]"
    if ([string]::IsNullOrWhiteSpace($answer)) { return $default }
    return $answer.Trim()
}

$psql = Find-Psql
if (-not $psql) {
    Write-Host "PostgreSQL client (psql.exe) was not found." -ForegroundColor Red
    Write-Host "Install PostgreSQL from https://www.postgresql.org/download/windows/ and re-run this script,"
    Write-Host "or leave the database on SQLite (remove MPK_DATABASE_URL from .env)."
    exit 1
}
Write-Host "Using psql: $psql" -ForegroundColor DarkGray

$dbHost = Read-Default "PostgreSQL host" "127.0.0.1"
$dbPort = Read-Default "PostgreSQL port" "5433"
$adminUser = Read-Default "PostgreSQL super-user" "postgres"
$adminPass = Read-Host "Password for $adminUser" -AsSecureString
$plain = [Runtime.InteropServices.Marshal]::PtrToStringAuto(
    [Runtime.InteropServices.Marshal]::SecureStringToBSTR($adminPass))

$appUser = "mpk_app"
$appPass = Read-Default "New password for application role $appUser" ([Guid]::NewGuid().ToString("N").Substring(0, 18))
$roUser = "mpk_ro"
$roPass = Read-Default "New password for read-only role $roUser" ([Guid]::NewGuid().ToString("N").Substring(0, 18))
$dbName = "mpk_property"

$env:PGPASSWORD = $plain
$probe = & $psql -h $dbHost -p $dbPort -U $adminUser -d postgres -tAc "SELECT 1" 2>&1
if ($LASTEXITCODE -ne 0) {
    Write-Host "Could not connect to PostgreSQL at ${dbHost}:${dbPort} as $adminUser." -ForegroundColor Red
    Write-Host $probe
    exit 1
}
Write-Host "Connected to PostgreSQL." -ForegroundColor Green

# Escape single quotes for SQL literals.
$appPassSql = $appPass.Replace("'", "''")
$roPassSql = $roPass.Replace("'", "''")
$appUserSql = $appUser.Replace("'", "''")
$roUserSql = $roUser.Replace("'", "''")

$sql = @"
DO `$`$ BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '$appUserSql') THEN
    CREATE ROLE $appUserSql LOGIN PASSWORD '$appPassSql';
  ELSE
    ALTER ROLE $appUserSql WITH LOGIN PASSWORD '$appPassSql';
  END IF;
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '$roUserSql') THEN
    CREATE ROLE $roUserSql LOGIN PASSWORD '$roPassSql';
  ELSE
    ALTER ROLE $roUserSql WITH LOGIN PASSWORD '$roPassSql';
  END IF;
END `$`$;
SELECT 'CREATE DATABASE $dbName OWNER $appUserSql'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = '$dbName')\gexec
ALTER DATABASE $dbName OWNER TO $appUserSql;
GRANT CONNECT ON DATABASE $dbName TO $roUserSql;
"@

$sqlFile = Join-Path $env:TEMP "mpk_pg_setup_$([Guid]::NewGuid().ToString('N')).sql"
try {
    Set-Content -Path $sqlFile -Value $sql -Encoding UTF8
    $output = & $psql -h $dbHost -p $dbPort -U $adminUser -d postgres -v ON_ERROR_STOP=1 -f $sqlFile 2>&1
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Database/role creation failed:" -ForegroundColor Red
        Write-Host $output
        exit 1
    }
}
finally {
    Remove-Item $sqlFile -ErrorAction SilentlyContinue
    $env:PGPASSWORD = $null
}

# Read-only grants for the Text-to-SQL role. The app owns the schema, so
# default privileges make future tables SELECT-able by mpk_ro automatically.
$env:PGPASSWORD = $plain
$grantSql = @"
GRANT USAGE ON SCHEMA public TO $roUserSql;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO $roUserSql;
GRANT SELECT ON ALL SEQUENCES IN SCHEMA public TO $roUserSql;
ALTER DEFAULT PRIVILEGES FOR ROLE $appUserSql IN SCHEMA public GRANT SELECT ON TABLES TO $roUserSql;
"@
$grantFile = Join-Path $env:TEMP "mpk_pg_grant_$([Guid]::NewGuid().ToString('N')).sql"
try {
    Set-Content -Path $grantFile -Value $grantSql -Encoding UTF8
    & $psql -h $dbHost -p $dbPort -U $adminUser -d $dbName -v ON_ERROR_STOP=1 -f $grantFile 2>&1 | Out-Null
}
finally {
    Remove-Item $grantFile -ErrorAction SilentlyContinue
    $env:PGPASSWORD = $null
}

# Write .env (preserving unrelated lines).
$envPath = Join-Path $root ".env"
$template = Join-Path $root ".env.example"
$lines = @()
if (Test-Path $envPath) {
    $lines = Get-Content $envPath
}
elseif (Test-Path $template) {
    $lines = Get-Content $template
}

function Set-EnvLine($lines, $key, $value) {
    $found = $false
    $out = @()
    foreach ($line in $lines) {
        if ($line -match "^\s*#?\s*$key=") {
            $out += "$key=$value"
            $found = $true
        }
        else { $out += $line }
    }
    if (-not $found) { $out += "$key=$value" }
    return $out
}

$escapedAppPass = [Uri]::EscapeDataString($appPass)
$escapedRoPass = [Uri]::EscapeDataString($roPass)
$appUrl = "postgresql+psycopg://${appUser}:$escapedAppPass@${dbHost}:${dbPort}/$dbName"
$roUrl = "postgresql+psycopg://${roUser}:$escapedRoPass@${dbHost}:${dbPort}/$dbName"

$lines = Set-EnvLine $lines "MPK_DATABASE_URL" $appUrl
$lines = Set-EnvLine $lines "MPK_DATABASE_READONLY_URL" $roUrl
Set-Content -Path $envPath -Value $lines -Encoding UTF8

Write-Host ""
Write-Host "PostgreSQL is ready." -ForegroundColor Green
Write-Host "  Database : $dbName on ${dbHost}:${dbPort}"
Write-Host "  App role : $appUser"
Write-Host "  Read-only: $roUser (used only by Text-to-SQL)"
Write-Host "  .env     : $envPath"
Write-Host ""
Write-Host "Next: run scripts\init_db.ps1 (or setup.ps1) to create the tables." -ForegroundColor Cyan
