$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$pythonExe = Join-Path $repoRoot ".venv\Scripts\python.exe"
$packagePaths = @(
    (Join-Path $repoRoot "ros2_ws\src\core\intent_parser"),
    (Join-Path $repoRoot "ros2_ws\src\core\safety_supervisor"),
    (Join-Path $repoRoot "ros2_ws\src\mocks\mock_hw"),
    (Join-Path $repoRoot "ros2_ws\src\core\task_manager"),
    (Join-Path $repoRoot "ros2_ws\src\bridges\perception_bridge"),
    (Join-Path $repoRoot "ros2_ws\src\apps\voice_gateway")
)
$filesToCompile = Get-ChildItem -Recurse -File -Include *.py (Join-Path $repoRoot "ros2_ws\src"), (Join-Path $repoRoot "tests"), (Join-Path $repoRoot "scripts"), (Join-Path $repoRoot "tools") | Select-Object -ExpandProperty FullName
$composeFile = Join-Path $repoRoot "compose\compose.yaml"
$downStackScript = Join-Path $PSScriptRoot "down_tfg_stack.ps1"
$scenarioScript = Join-Path $PSScriptRoot "run_mock_scenarios.ps1"

$env:PYTHONPATH = ($packagePaths -join ";")
$env:PYTHONDONTWRITEBYTECODE = "1"
$env:TFG_REPO_ROOT = $repoRoot
$env:VOICE_GATEWAY_TRANSCRIBER = if ($env:VOICE_GATEWAY_TRANSCRIBER) { $env:VOICE_GATEWAY_TRANSCRIBER } else { "mock" }
$env:VOICE_GATEWAY_USE_ROS_ORCHESTRATOR = if ($env:VOICE_GATEWAY_USE_ROS_ORCHESTRATOR) { $env:VOICE_GATEWAY_USE_ROS_ORCHESTRATOR } else { "1" }

function Wait-RosMockWorkspaceReady {
    param(
        [string]$ComposeFilePath,
        [int]$TimeoutSeconds = 180
    )

    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        docker compose -f $ComposeFilePath exec -T ros-mock-stack bash -lc "test -f /opt/tfg_ws/install/setup.bash" *> $null
        if ($LASTEXITCODE -eq 0) {
            return
        }
        Start-Sleep -Seconds 2
    }

    throw "ros-mock-stack no termino de preparar /opt/tfg_ws/install/setup.bash dentro del tiempo esperado."
}

try {
    & $downStackScript *> $null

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
    docker compose -f $composeFile --profile sim up -d ros-mock-stack
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    Wait-RosMockWorkspaceReady -ComposeFilePath $composeFile
    docker compose -f $composeFile --profile sim up -d voice-gateway-mock
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    Start-Sleep -Seconds 8
    & (Join-Path $PSScriptRoot "smoke_gateway.ps1")
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    & $scenarioScript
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
