$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$composeFile = Join-Path $repoRoot "compose\compose.yaml"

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

function Wait-RosMockServiceReady {
    param(
        [string]$ComposeFilePath,
        [string]$ServiceName = "/hri/submit_high_level_command",
        [int]$TimeoutSeconds = 180
    )

    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        docker compose -f $ComposeFilePath exec -T ros-mock-stack bash -lc "source /opt/ros/humble/setup.bash && if [ -f /opt/tfg_ws/install/setup.bash ]; then source /opt/tfg_ws/install/setup.bash; fi && ros2 service list | grep -Fx '$ServiceName'" *> $null
        if ($LASTEXITCODE -eq 0) {
            return
        }
        Start-Sleep -Seconds 2
    }

    throw "ros-mock-stack no expuso el servicio $ServiceName dentro del tiempo esperado."
}

& (Join-Path $PSScriptRoot "down_tfg_stack.ps1") *> $null
& (Join-Path $PSScriptRoot "build_docker_stack.ps1")
docker compose -f $composeFile --profile sim up -d ros-mock-stack
if ($LASTEXITCODE -ne 0) {
    throw "No se pudo levantar ros-mock-stack"
}
Wait-RosMockWorkspaceReady -ComposeFilePath $composeFile
Wait-RosMockServiceReady -ComposeFilePath $composeFile
docker compose -f $composeFile --profile sim up -d voice-gateway-mock
if ($LASTEXITCODE -ne 0) {
    throw "No se pudo levantar voice-gateway-mock"
}
docker compose -f $composeFile ps

Write-Host "Stack mock levantado en Docker."
Write-Host "Gateway: http://127.0.0.1:8000"
Write-Host "Escenarios: .\scripts\run_mock_scenarios.ps1"
Write-Host "Parar: .\scripts\down_tfg_stack.ps1"
