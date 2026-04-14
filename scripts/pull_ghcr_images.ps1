$ErrorActionPreference = "Stop"

$namespace = if ($env:TFG_GHCR_NAMESPACE) { $env:TFG_GHCR_NAMESPACE } else { "ghcr.io/tfg-go2-ikerperez" }
$tag = if ($args.Count -gt 0 -and $args[0]) { $args[0] } elseif ($env:TFG_RELEASE_TAG) { $env:TFG_RELEASE_TAG } else { "stable" }
$images = @("robot-base", "robot-unitree", "robot-app-dev", "robot-release")

foreach ($image in $images) {
    $ref = "$namespace/$image`:$tag"
    Write-Host "Pulling $ref"
    docker pull $ref
    if ($LASTEXITCODE -ne 0) {
        throw "No se pudo descargar $ref"
    }
}

Write-Host "GHCR images pulled for tag $tag"
