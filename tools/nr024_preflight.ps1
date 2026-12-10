# Run one authorized NR-024 read-only hosted PostgreSQL preflight check.
# Requires an explicit interactive masked password; never executes migrations or writes.
param(
    [Parameter(Mandatory = $true)]
    [string]$CaCertPath,
    [Parameter(Mandatory = $true)]
    [string]$ReportPath,
    [string]$InventorySqlPath = (Join-Path $PSScriptRoot '..\integration\nr024_catalog.sql'),
    [switch]$Direct
)

$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot '..\.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw 'The NeuroRoute Python environment was not found.'
}
if (-not (Test-Path -LiteralPath $CaCertPath -PathType Leaf)) {
    throw 'The official Supabase CA certificate file was not found.'
}

$expectedCaSha256 = '700723581420DD1AC98FD7E9AC529F0EF210EADCAF87FC868A3AD7D114C2F3B7'
$actualCaSha256 = (Get-FileHash -LiteralPath $CaCertPath -Algorithm SHA256).Hash
if ($actualCaSha256 -ne $expectedCaSha256) {
    throw 'Official Supabase CA checksum did not match.'
}

$securePassword = Read-Host 'Current project database password (masked, raw text)' -AsSecureString
try {
    $env:NR024_RESET_DATABASE_PASSWORD = [System.Net.NetworkCredential]::new('', $securePassword).Password
    $arguments = @(
        '-B', '-m', 'neuroroute.database.preflight',
        '--ca-cert', $CaCertPath,
        '--report', $ReportPath
    )
    if ($InventorySqlPath -and (Test-Path -LiteralPath $InventorySqlPath -PathType Leaf)) {
        $arguments += @('--inventory-sql', $InventorySqlPath)
    }
    if ($Direct) {
        $arguments += '--direct'
    }
    & $python @arguments
    $preflightExitCode = $LASTEXITCODE
} finally {
    Remove-Item Env:NR024_RESET_DATABASE_PASSWORD -ErrorAction SilentlyContinue
    $securePassword.Dispose()
}

exit $preflightExitCode
