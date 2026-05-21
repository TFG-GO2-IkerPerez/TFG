param(
    [switch]$StopComposeProject
)

$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$composeFile = Join-Path $repoRoot "compose\compose.yaml"
$composeProfiles = @("dev", "voice", "sim", "hw", "asr-whisper", "asr-vosk", "asr-openai")
$composeProjectName = if ($env:TFG_COMPOSE_PROJECT) { $env:TFG_COMPOSE_PROJECT } else { "tfg-go2" }
$sourceRepoUrl = if ($env:SOURCE_REPO_URL) { $env:SOURCE_REPO_URL } else { "https://github.com/TFG-GO2-IkerPerez/TFG" }
$projectImageSourceLabel = "org.opencontainers.image.source=$sourceRepoUrl"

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

function Get-TfgContainerNames {
    $names = New-Object System.Collections.Generic.List[string]
    $filters = @(
        "label=$projectImageSourceLabel",
        "label=com.docker.compose.project=$composeProjectName"
    )

    foreach ($filter in $filters) {
        $containerLines = & docker ps -a --filter $filter --format "{{.Names}}"
        if ($LASTEXITCODE -ne 0) {
            throw "No se pudo consultar el estado de los contenedores Docker del proyecto TFG."
        }

        foreach ($line in $containerLines) {
            if ($line -and $line.Trim().Length -gt 0 -and -not $names.Contains($line)) {
                $names.Add($line)
            }
        }
    }

    return @($names)
}

docker info *> $null
if ($LASTEXITCODE -ne 0) {
    throw "Docker no tiene daemon Linux disponible. Arranca Docker Desktop o Docker Engine antes de limpiar artefactos."
}

if ($StopComposeProject) {
    $command = @("docker", "compose", "-f", $composeFile)
    foreach ($profile in $composeProfiles) {
        $command += @("--profile", $profile)
    }
    $command += @("down", "--remove-orphans")
    Invoke-NativeChecked -Command $command
}

$containers = Get-TfgContainerNames
if ($containers.Count -gt 0) {
    Write-Warning "Siguen existiendo contenedores TFG ($($containers -join ', ')). La poda eliminara solo imagenes colgantes no usadas."
}

Invoke-NativeChecked -Command @("docker", "image", "prune", "-f", "--filter", "label=$projectImageSourceLabel")
