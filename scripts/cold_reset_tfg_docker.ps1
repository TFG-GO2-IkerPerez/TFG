$ErrorActionPreference = "Stop"

$composeProjectName = if ($env:TFG_COMPOSE_PROJECT) { $env:TFG_COMPOSE_PROJECT } else { "tfg-go2" }
$sourceRepoUrl = if ($env:SOURCE_REPO_URL) { $env:SOURCE_REPO_URL } else { "https://github.com/TFG-GO2-IkerPerez/TFG" }
$projectImageSourceLabel = "org.opencontainers.image.source=$sourceRepoUrl"
$projectVolumes = @(
    "${composeProjectName}_ros2_build",
    "${composeProjectName}_ros2_install",
    "${composeProjectName}_ros2_log",
    "${composeProjectName}_pip_cache"
)

function Invoke-DockerCommand {
    param(
        [Parameter(Mandatory = $true)]
        [string[]]$Command
    )

    & $Command[0] $Command[1..($Command.Length - 1)]
    if ($LASTEXITCODE -ne 0) {
        throw "El comando fallo con salida ${LASTEXITCODE}: $($Command -join ' ')"
    }
}

& (Join-Path $PSScriptRoot "down_tfg_stack.ps1")
if ($LASTEXITCODE -ne 0) {
    throw "El teardown del stack TFG fallo con salida ${LASTEXITCODE}."
}

foreach ($volume in $projectVolumes) {
    $null = & docker volume inspect $volume --format "{{.Name}}`t{{.Driver}}`t{{.Mountpoint}}`t{{.Scope}}`t{{.CreatedAt}}" 2>$null
    if ($LASTEXITCODE -eq 0) {
        Write-Host "Removing volume $volume"
        Invoke-DockerCommand -Command @("docker", "volume", "rm", $volume)
    }
}

$danglingImages = & docker image ls --filter "dangling=true" --filter "label=$projectImageSourceLabel" -q
if ($LASTEXITCODE -ne 0) {
    throw "No se pudo consultar las imagenes colgantes del proyecto TFG."
}

if ($danglingImages) {
    Write-Host "Pruning dangling TFG images"
    Invoke-DockerCommand -Command @("docker", "image", "prune", "-f", "--filter", "label=$projectImageSourceLabel")
}

Write-Host "Cold reset TFG completed"
