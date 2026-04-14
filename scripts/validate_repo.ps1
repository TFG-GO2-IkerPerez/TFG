$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$pythonExe = Join-Path $repoRoot ".venv\Scripts\python.exe"
$packagePaths = @(
    (Join-Path $repoRoot "ros2_ws\src\core\intent_parser"),
    (Join-Path $repoRoot "ros2_ws\src\core\safety_supervisor"),
    (Join-Path $repoRoot "ros2_ws\src\mocks\mock_hw"),
    (Join-Path $repoRoot "ros2_ws\src\core\task_manager"),
    (Join-Path $repoRoot "ros2_ws\src\apps\voice_gateway")
)
$filesToCompile = Get-ChildItem -Recurse -File -Include *.py (Join-Path $repoRoot "ros2_ws\src"), (Join-Path $repoRoot "tests"), (Join-Path $repoRoot "scripts"), (Join-Path $repoRoot "tools") | Select-Object -ExpandProperty FullName
$composeFile = Join-Path $repoRoot "compose\compose.yaml"
$downStackScript = Join-Path $PSScriptRoot "down_tfg_stack.ps1"

$env:PYTHONPATH = ($packagePaths -join ";")
$env:PYTHONDONTWRITEBYTECODE = "1"
$env:TFG_REPO_ROOT = $repoRoot
$env:VOICE_GATEWAY_TRANSCRIBER = if ($env:VOICE_GATEWAY_TRANSCRIBER) { $env:VOICE_GATEWAY_TRANSCRIBER } else { "mock" }
$env:VOICE_GATEWAY_USE_ROS_ORCHESTRATOR = if ($env:VOICE_GATEWAY_USE_ROS_ORCHESTRATOR) { $env:VOICE_GATEWAY_USE_ROS_ORCHESTRATOR } else { "1" }

try {
    if (Test-Path $pythonExe) {
        & $pythonExe -m pytest
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        & $pythonExe -m py_compile $filesToCompile
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }
    else {
        py -3 -m pytest
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        py -3 -m py_compile $filesToCompile
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }

    docker compose -f $composeFile --profile dev --profile voice --profile sim config --quiet | Out-Null
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    docker compose -f $composeFile --profile hw config --quiet | Out-Null
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    & (Join-Path $PSScriptRoot "build_docker_stack.ps1")
    docker compose -f $composeFile --profile sim up -d ros-mock-stack voice-gateway-mock
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    Start-Sleep -Seconds 8
    & (Join-Path $PSScriptRoot "smoke_gateway.ps1")
    exit $LASTEXITCODE
}
finally {
    try {
        & $downStackScript | Out-Null
    }
    catch {
        Write-Warning "No se pudo ejecutar el teardown Docker en cleanup: $($_.Exception.Message)"
    }
    & (Join-Path $PSScriptRoot "clean_repo.ps1")
}
