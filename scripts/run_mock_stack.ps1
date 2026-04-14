$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$composeFile = Join-Path $repoRoot "compose\compose.yaml"

$env:TFG_REPO_ROOT = $repoRoot
$env:VOICE_GATEWAY_TRANSCRIBER = if ($env:VOICE_GATEWAY_TRANSCRIBER) { $env:VOICE_GATEWAY_TRANSCRIBER } else { "mock" }
$env:VOICE_GATEWAY_USE_ROS_ORCHESTRATOR = if ($env:VOICE_GATEWAY_USE_ROS_ORCHESTRATOR) { $env:VOICE_GATEWAY_USE_ROS_ORCHESTRATOR } else { "1" }

& (Join-Path $PSScriptRoot "build_docker_stack.ps1")
docker compose -f $composeFile --profile sim up -d ros-mock-stack voice-gateway-mock
docker compose -f $composeFile ps

Write-Host "Stack mock levantado en Docker."
Write-Host "Gateway: http://127.0.0.1:8000"
Write-Host "Parar: docker compose -f compose/compose.yaml down"
