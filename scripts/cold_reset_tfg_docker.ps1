param()

$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$composeProjectName = if ($env:TFG_COMPOSE_PROJECT) { $env:TFG_COMPOSE_PROJECT } else { "tfg-go2" }
$sourceRepoUrl = if ($env:SOURCE_REPO_URL) { $env:SOURCE_REPO_URL } else { "https://github.com/TFG-GO2-IkerPerez/TFG" }
$projectImageSourceLabel = "org.opencontainers.image.source=$sourceRepoUrl"
$downStackScript = Join-Path $PSScriptRoot "down_tfg_stack.ps1"
$volumeNames = @(
    ("{0}_ros2_build" -f $composeProjectName),
    ("{0}_ros2_install" -f $composeProjectName),
    ("{0}_ros2_log" -f $composeProjectName),
    ("{0}_pip_cache" -f $composeProjectName)
)

function Invoke-NativeChecked {
    param(
        [Parameter(Mandatory = $true)]
        [string[]]$Command
    )

    & $Command[0] $Command[1..($Command.Length - 1)]
    if ($LASTEXITCODE -ne 0) {
        throw "El comando fallo con salida ${LASTEXITCODE}: $($Command -join ' ')"
    }
}

docker info *> $null
if ($LASTEXITCODE -ne 0) {
    throw "Docker no tiene daemon Linux disponible. Arranca Docker Desktop o Docker Engine antes de ejecutar el reset frio."
}

Invoke-NativeChecked -Command @("powershell", "-ExecutionPolicy", "Bypass", "-File", $downStackScript)

$existingVolumes = @(& docker volume ls --format "{{.Name}}")
if ($LASTEXITCODE -ne 0) {
    throw "No se pudo consultar el inventario de volumenes Docker."
}

foreach ($volumeName in $volumeNames) {
    if ($existingVolumes -contains $volumeName) {
        Write-Host "Removing volume $volumeName"
        Invoke-NativeChecked -Command @("docker", "volume", "rm", $volumeName)
    }
    else {
        Write-Host "Volume not present: $volumeName"
    }
}

Invoke-NativeChecked -Command @("docker", "image", "prune", "-f", "--filter", "label=$projectImageSourceLabel")

Write-Host "Cold reset TFG completado: stack bajado, volumenes del proyecto eliminados y residuos colgantes podados."
