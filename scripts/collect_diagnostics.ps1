param(
    [string]$BaseUrl = "http://127.0.0.1:8000"
)

$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$pythonExe = Join-Path $repoRoot ".venv\Scripts\python.exe"
$scriptPath = Join-Path $repoRoot "tools\collect_diagnostics.py"

if (Test-Path $pythonExe) {
    & $pythonExe $scriptPath --profile generic --base-url $BaseUrl
    exit $LASTEXITCODE
}

py -3 $scriptPath --profile generic --base-url $BaseUrl
