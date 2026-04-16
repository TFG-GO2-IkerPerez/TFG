$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$composeFile = Join-Path $repoRoot "compose\compose.yaml"
$tag = if ($args.Count -gt 0 -and $args[0]) { $args[0] } elseif ($env:TFG_RELEASE_TAG) { $env:TFG_RELEASE_TAG } else { "stable" }
$namespace = if ($env:TFG_GHCR_NAMESPACE) { $env:TFG_GHCR_NAMESPACE } else { "ghcr.io/tfg-go2-ikerperez" }
$packageSuffix = if ($tag -eq "stable" -or $tag -match "^v") { "" } else { "-internal" }
$downStackScript = Join-Path $repoRoot "scripts\down_tfg_stack.ps1"
$scenarioScript = Join-Path $repoRoot "scripts\run_mock_scenarios.ps1"

$env:TFG_RELEASE_IMAGE = if ($env:TFG_RELEASE_IMAGE) { $env:TFG_RELEASE_IMAGE } else { "$namespace/robot-release$packageSuffix`:$tag" }
$env:VOICE_GATEWAY_USE_ROS_ORCHESTRATOR = if ($env:VOICE_GATEWAY_USE_ROS_ORCHESTRATOR) { $env:VOICE_GATEWAY_USE_ROS_ORCHESTRATOR } else { "0" }

function Assert-GatewayPortFree {
    $lastError = $null
    for ($attempt = 0; $attempt -lt 10; $attempt++) {
        $listener = $null
        try {
            $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, 8000)
            $listener.Start()
            return
        }
        catch {
            $lastError = $_.Exception.Message
            Start-Sleep -Seconds 1
        }
        finally {
            if ($listener -is [System.Net.Sockets.TcpListener]) {
                $listener.Stop()
            }
        }
    }

    throw "El puerto 8000 sigue ocupado despues del teardown del stack TFG. Detalle: $lastError"
}

try {
    & $downStackScript *> $null
    Assert-GatewayPortFree
    & (Join-Path $repoRoot "scripts\pull_ghcr_images.ps1") $tag
    docker compose -f $composeFile --profile release up -d voice-gateway-release
    if ($LASTEXITCODE -ne 0) {
        throw "No se pudo levantar voice-gateway-release"
    }
    & (Join-Path $repoRoot "scripts\smoke_gateway.ps1")
    if ($LASTEXITCODE -ne 0) {
        throw "El smoke HTTP del gateway publicado fallo"
    }
    & $scenarioScript
    if ($LASTEXITCODE -ne 0) {
        throw "Los escenarios mock del gateway publicado fallaron"
    }
    docker compose -f $composeFile ps
    if ($LASTEXITCODE -ne 0) {
        throw "No se pudo inspeccionar el estado de Compose"
    }
    Write-Host "GHCR release image validated successfully: $($env:TFG_RELEASE_IMAGE)"
}
finally {
    & (Join-Path $repoRoot "scripts\down_tfg_stack.ps1") *> $null
}
