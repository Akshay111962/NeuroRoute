# Validate a password locally. This launcher never calls the hosted preflight.
$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot '..\.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw 'The NeuroRoute Python environment was not found.'
}

$securePassword = Read-Host 'Project database password (masked, local validation only)' -AsSecureString
try {
    $env:NR024_RESET_DATABASE_PASSWORD = [System.Net.NetworkCredential]::new('', $securePassword).Password
    & $python -B -m neuroroute.database.password_input
    $validationExitCode = $LASTEXITCODE
} finally {
    Remove-Item Env:NR024_RESET_DATABASE_PASSWORD -ErrorAction SilentlyContinue
    $securePassword.Dispose()
}

exit $validationExitCode
