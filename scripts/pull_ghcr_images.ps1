$ErrorActionPreference = "Stop"

$namespace = if ($env:TFG_GHCR_NAMESPACE) { $env:TFG_GHCR_NAMESPACE } else { "ghcr.io/tfg-go2-ikerperez" }
$tag = if ($args.Count -gt 0 -and $args[0]) { $args[0] } elseif ($env:TFG_RELEASE_TAG) { $env:TFG_RELEASE_TAG } else { "stable" }
$images = @("robot-base", "robot-unitree", "robot-app-dev", "robot-release")

foreach ($image in $images) {
    $ref = "$namespace/$image`:$tag"
    Write-Host "Pulling $ref"
    $pullOutput = & docker pull $ref 2>&1
    if ($LASTEXITCODE -ne 0) {
        $outputText = ($pullOutput | Out-String).Trim()
        if ($outputText -match "unauthorized|denied") {
            throw "No se pudo descargar $ref. GHCR responde unauthorized/denied: revisa la visibilidad del paquete o autentica gh/docker con scope read:packages."
        }

        throw "No se pudo descargar $ref. Salida: $outputText"
    }
}

Write-Host "GHCR images pulled for tag $tag"
