param(
    [string]$BaseUrl = "http://127.0.0.1:8000"
)

$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$pythonExe = Join-Path $repoRoot ".venv\Scripts\python.exe"
$scriptPath = Join-Path $repoRoot "tools\inventory_tfg_stack.py"

if (Test-Path $pythonExe) {
    & $pythonExe $scriptPath --base-url $BaseUrl
    exit $LASTEXITCODE
}

py -3 $scriptPath --base-url $BaseUrl
