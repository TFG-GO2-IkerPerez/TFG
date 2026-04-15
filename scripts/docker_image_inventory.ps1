$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$composeProjectName = if ($env:TFG_COMPOSE_PROJECT) { $env:TFG_COMPOSE_PROJECT } else { "tfg-go2" }
$sourceRepoUrl = if ($env:SOURCE_REPO_URL) { $env:SOURCE_REPO_URL } else { "https://github.com/TFG-GO2-IkerPerez/TFG" }
$projectImageSourceLabel = "org.opencontainers.image.source=$sourceRepoUrl"

function Get-OutputOrDefault {
    param(
        [Parameter(Mandatory = $true)]
        [string[]]$Command
    )

    $output = & $Command[0] $Command[1..($Command.Length - 1)]
    if ($LASTEXITCODE -ne 0) {
        throw "El comando fallo con salida ${LASTEXITCODE}: $($Command -join ' ')"
    }

    if ($output) {
        return $output
    }

    return @("<vacio>")
}

function Get-TfgContainerInventory {
    $names = New-Object System.Collections.Generic.List[string]
    $filters = @(
        "label=$projectImageSourceLabel",
        "label=com.docker.compose.project=$composeProjectName"
    )

    foreach ($filter in $filters) {
        $rows = & docker ps -a --filter $filter --format "{{.Names}}`t{{.Image}}`t{{.Status}}"
        if ($LASTEXITCODE -ne 0) {
            throw "No se pudo consultar el inventario de contenedores Docker del proyecto TFG."
        }

        foreach ($row in $rows) {
            if ($row -and $row.Trim().Length -gt 0 -and -not $names.Contains($row)) {
                $names.Add($row)
            }
        }
    }

    if ($names.Count -eq 0) {
        return @("<vacio>")
    }

    return @("NAMES`tIMAGE`tSTATUS") + @($names)
}

function Get-TfgVolumeInventory {
    $volumeNames = @(
        ("{0}_ros2_build" -f $composeProjectName),
        ("{0}_ros2_install" -f $composeProjectName),
        ("{0}_ros2_log" -f $composeProjectName),
        ("{0}_pip_cache" -f $composeProjectName)
    )
    $rows = & docker volume ls --format "{{.Name}}`t{{.Driver}}"
    if ($LASTEXITCODE -ne 0) {
        throw "No se pudo consultar el inventario de volumenes Docker del proyecto TFG."
    }

    $filtered = New-Object System.Collections.Generic.List[string]
    foreach ($row in $rows) {
        if (-not $row -or $row.Trim().Length -eq 0) {
            continue
        }

        $volumeName = ($row -split "`t")[0]
        if ($volumeNames -contains $volumeName) {
            $filtered.Add($row)
        }
    }

    if ($filtered.Count -eq 0) {
        return @("<vacio>")
    }

    return @("NAME`tDRIVER") + @($filtered)
}

docker info *> $null
if ($LASTEXITCODE -ne 0) {
    throw "Docker no tiene daemon Linux disponible. Arranca Docker Desktop o Docker Engine antes de revisar imagenes."
}

$taggedImages = Get-OutputOrDefault -Command @(
    "docker", "image", "ls",
    "--filter", "reference=tfg/*",
    "--format", "table {{.Repository}}`t{{.Tag}}`t{{.ID}}`t{{.CreatedSince}}`t{{.Size}}"
)
$danglingImages = Get-OutputOrDefault -Command @(
    "docker", "image", "ls",
    "--filter", "dangling=true",
    "--filter", "label=$projectImageSourceLabel",
    "--format", "table {{.Repository}}`t{{.Tag}}`t{{.ID}}`t{{.CreatedSince}}`t{{.Size}}"
)
$containers = Get-TfgContainerInventory
$volumes = Get-TfgVolumeInventory

Write-Host "== Imagenes TFG etiquetadas ==" -ForegroundColor Cyan
$taggedImages | ForEach-Object { Write-Host $_ }
Write-Host ""
Write-Host "== Imagenes TFG colgantes ==" -ForegroundColor Cyan
$danglingImages | ForEach-Object { Write-Host $_ }
Write-Host ""
Write-Host "== Contenedores TFG ==" -ForegroundColor Cyan
$containers | ForEach-Object { Write-Host $_ }
Write-Host ""
Write-Host "== Volumenes TFG ==" -ForegroundColor Cyan
$volumes | ForEach-Object { Write-Host $_ }
