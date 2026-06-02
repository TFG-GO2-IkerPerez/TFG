param(
    [ValidateSet("mock", "whisper", "openai")]
    [string]$Backend = "mock"
)

$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$composeFile = Join-Path $repoRoot "compose\compose.yaml"

$env:TFG_REPO_ROOT = $repoRoot
$env:VOICE_GATEWAY_USE_ROS_ORCHESTRATOR = if ($env:VOICE_GATEWAY_USE_ROS_ORCHESTRATOR) { $env:VOICE_GATEWAY_USE_ROS_ORCHESTRATOR } else { "1" }

switch ($Backend) {
    "mock" {
        $profileName = "sim"
        $gatewayService = "voice-gateway-mock"
        $env:VOICE_GATEWAY_TRANSCRIBER = "mock"
    }
    "whisper" {
        $profileName = "asr-whisper"
        $gatewayService = "voice-gateway-whisper"
        $env:VOICE_GATEWAY_TRANSCRIBER = "faster_whisper"
    }
    "openai" {
        $profileName = "asr-openai"
        $gatewayService = "voice-gateway-openai"
        $env:VOICE_GATEWAY_TRANSCRIBER = "openai"
        if (-not $env:OPENAI_API_KEY) {
            throw "OPENAI_API_KEY no esta configurado. Usa -Backend mock, -Backend whisper o exporta OPENAI_API_KEY antes de arrancar."
        }
    }
}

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

function Wait-HttpReady {
    param(
        [string]$Url = "http://127.0.0.1:8000/api/health",
        [int]$TimeoutSeconds = 120
    )

    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        try {
            $response = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 5
            if ($response.StatusCode -ge 200 -and $response.StatusCode -lt 500) {
                return
            }
        } catch {
            Start-Sleep -Seconds 2
            continue
        }
        Start-Sleep -Seconds 2
    }

    throw "voice_gateway no respondio en $Url dentro del tiempo esperado."
}

& (Join-Path $PSScriptRoot "down_tfg_stack.ps1") *> $null
& (Join-Path $PSScriptRoot "build_docker_stack.ps1")
docker compose -f $composeFile --profile $profileName up -d ros-mock-stack
if ($LASTEXITCODE -ne 0) {
    throw "No se pudo levantar ros-mock-stack"
}
Wait-RosMockWorkspaceReady -ComposeFilePath $composeFile
Wait-RosMockServiceReady -ComposeFilePath $composeFile
docker compose -f $composeFile --profile $profileName up -d $gatewayService
if ($LASTEXITCODE -ne 0) {
    throw "No se pudo levantar $gatewayService"
}
Wait-HttpReady
docker compose -f $composeFile ps

Write-Host "Stack de demo levantado en Docker."
Write-Host "Backend de voz: $Backend"
Write-Host "Gateway: http://127.0.0.1:8000"
Write-Host "Escenarios: .\scripts\run_mock_scenarios.ps1"
Write-Host "Parar: .\scripts\down_tfg_stack.ps1"
