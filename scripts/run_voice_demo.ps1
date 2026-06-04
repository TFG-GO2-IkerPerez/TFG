param(
    [string]$BaseUrl = "http://127.0.0.1:8000",
    [string]$Campaign = "",
    [ValidateSet("mock", "whisper", "openai")]
    [string]$Backend = "mock",
    [switch]$NoBrowser
)

$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$reportPath = Join-Path $repoRoot "var\mock_reports\latest.json"
$demoUrl = "$BaseUrl/demo"
$resolvedCampaign = if ($Campaign) {
    $Campaign
} elseif ($Backend -eq "mock") {
    "voice_simulation_audio_demo"
} else {
    "voice_visual_demo_text"
}

Write-Host ""
Write-Host "[TFG] Demo visual de voz + simulacion" -ForegroundColor Cyan
Write-Host "[TFG] Repo: $repoRoot"
Write-Host "[TFG] Backend de voz: $Backend"
Write-Host "[TFG] Campania: $resolvedCampaign"
Write-Host ""

& (Join-Path $PSScriptRoot "run_mock_stack.ps1") -Backend $Backend
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

Write-Host ""
Write-Host "[TFG] Ejecutando campania de demo..." -ForegroundColor Cyan
& (Join-Path $PSScriptRoot "run_mock_scenarios.ps1") -BaseUrl $BaseUrl -Campaign $resolvedCampaign
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

Write-Host ""
Write-Host "[PASS] Demo lista" -ForegroundColor Green
Write-Host "Pantalla visual: $demoUrl"
Write-Host "Backend de voz: $Backend"
Write-Host "Gateway: $BaseUrl"
Write-Host "Contrato: $BaseUrl/api/action-contract"
Write-Host "Actividad: $BaseUrl/api/activity/recent"
Write-Host "Reporte: $reportPath"
Write-Host "Parar stack: .\scripts\down_tfg_stack.ps1"

if (-not $NoBrowser) {
    Start-Process $demoUrl
}
