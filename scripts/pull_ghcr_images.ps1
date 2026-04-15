$ErrorActionPreference = "Stop"

$namespace = if ($env:TFG_GHCR_NAMESPACE) { $env:TFG_GHCR_NAMESPACE } else { "ghcr.io/tfg-go2-ikerperez" }
$tag = if ($args.Count -gt 0 -and $args[0]) { $args[0] } elseif ($env:TFG_RELEASE_TAG) { $env:TFG_RELEASE_TAG } else { "stable" }
$packageSuffix = if ($tag -eq "stable" -or $tag -match "^v") { "" } else { "-internal" }
$images = @(
    "robot-base$packageSuffix",
    "robot-unitree$packageSuffix",
    "robot-app-dev$packageSuffix",
    "robot-release$packageSuffix"
)
$defaultReleaseImage = "$namespace/robot-release$packageSuffix`:$tag"

if (-not $env:TFG_RELEASE_IMAGE) {
    $env:TFG_RELEASE_IMAGE = $defaultReleaseImage
}

function Invoke-DockerPull {
    param(
        [Parameter(Mandatory = $true)]
        [string]$Reference
    )

    $quotedReference = '"' + $Reference.Replace('"', '\"') + '"'
    $output = & cmd /d /c "docker pull $quotedReference 2>&1"
    return @{
        ExitCode = $LASTEXITCODE
        Output = ($output | Out-String).Trim()
    }
}

foreach ($image in $images) {
    $ref = "$namespace/$image`:$tag"
    Write-Host "Pulling $ref"
    $result = Invoke-DockerPull -Reference $ref
    if ($result.ExitCode -ne 0) {
        $message = $result.Output
        if ($message -match "unauthorized|denied") {
            throw "No se pudo descargar $ref. GHCR devolvio unauthorized: la imagen sigue privada o este cliente no esta autenticado con read:packages."
        }
        throw "No se pudo descargar $ref. Salida: $message"
    }
}

Write-Host "GHCR images pulled for tag $tag"
