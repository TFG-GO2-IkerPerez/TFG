param(
    [string]$BaseUrl = "http://127.0.0.1:8000",
    [string]$Campaign = "baseline_contract"
)

$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$pythonExe = Join-Path $repoRoot ".venv\Scripts\python.exe"
$runnerScript = Join-Path $repoRoot "tools\run_mock_scenarios.py"

if (Test-Path $pythonExe) {
    & $pythonExe $runnerScript --base-url $BaseUrl --campaign $Campaign
    exit $LASTEXITCODE
}

py -3 $runnerScript --base-url $BaseUrl --campaign $Campaign
