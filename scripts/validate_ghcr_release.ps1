$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$composeFile = Join-Path $repoRoot "compose\compose.yaml"
$tag = if ($args.Count -gt 0 -and $args[0]) { $args[0] } elseif ($env:TFG_RELEASE_TAG) { $env:TFG_RELEASE_TAG } else { "stable" }
$namespace = if ($env:TFG_GHCR_NAMESPACE) { $env:TFG_GHCR_NAMESPACE } else { "ghcr.io/tfg-go2-ikerperez" }
$packageSuffix = if ($tag -eq "stable" -or $tag -match "^v") { "" } else { "-internal" }

$env:TFG_RELEASE_IMAGE = if ($env:TFG_RELEASE_IMAGE) { $env:TFG_RELEASE_IMAGE } else { "$namespace/robot-release$packageSuffix`:$tag" }
$env:VOICE_GATEWAY_USE_ROS_ORCHESTRATOR = if ($env:VOICE_GATEWAY_USE_ROS_ORCHESTRATOR) { $env:VOICE_GATEWAY_USE_ROS_ORCHESTRATOR } else { "0" }

try {
    & (Join-Path $repoRoot "scripts\pull_ghcr_images.ps1") $tag
    docker compose -f $composeFile --profile release up -d voice-gateway-release
    if ($LASTEXITCODE -ne 0) {
        throw "No se pudo levantar voice-gateway-release"
    }
    & (Join-Path $repoRoot "scripts\smoke_gateway.ps1")
    docker compose -f $composeFile ps
    if ($LASTEXITCODE -ne 0) {
        throw "No se pudo inspeccionar el estado de Compose"
    }
    Write-Host "GHCR release image validated successfully: $($env:TFG_RELEASE_IMAGE)"
}
finally {
    & (Join-Path $repoRoot "scripts\down_tfg_stack.ps1") *> $null
}
