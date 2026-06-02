param(
    [switch]$StopComposeProject
)

$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $repoRoot

$composeFile = Join-Path $repoRoot "compose\compose.yaml"
$composeProfiles = @("dev", "voice", "sim", "hw", "asr-whisper", "asr-vosk", "asr-openai")
$composeProjectName = if ($env:TFG_COMPOSE_PROJECT) { $env:TFG_COMPOSE_PROJECT } else { "tfg-go2" }
$sourceRepoUrl = if ($env:SOURCE_REPO_URL) { $env:SOURCE_REPO_URL } else { "https://github.com/TFG-GO2-IkerPerez/TFG" }
$projectImageSourceLabel = "org.opencontainers.image.source=$sourceRepoUrl"
$vcsRef = if ($env:VCS_REF) { $env:VCS_REF } else { "local" }
$versionTag = if ($env:VERSION_TAG) { $env:VERSION_TAG } else { "local" }
$hostUid = if ($env:TFG_UID) { $env:TFG_UID } else { "1000" }
$hostGid = if ($env:TFG_GID) { $env:TFG_GID } else { "1000" }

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

function Stop-TfgComposeProject {
    $command = @("docker", "compose", "-f", $composeFile)
    foreach ($profile in $composeProfiles) {
        $command += @("--profile", $profile)
    }
    $command += @("down", "--remove-orphans")
    Invoke-NativeChecked -Command $command
}

function Assert-BuildSafe {
    $containers = Get-TfgContainerNames
    if ($containers.Count -eq 0) {
        return
    }

    if ($script:StopComposeProject) {
        Stop-TfgComposeProject
        return
    }

    $containerList = $containers -join ", "
    throw "Hay contenedores Docker del proyecto TFG presentes ($containerList). Bajalos con 'docker compose -f $composeFile --profile dev --profile voice --profile sim --profile hw --profile asr-whisper --profile asr-vosk --profile asr-openai down --remove-orphans' o vuelve a ejecutar este script con -StopComposeProject antes de reconstruir imagenes."
}

function Prune-TfgDanglingImages {
    Invoke-NativeChecked -Command @("docker", "image", "prune", "-f", "--filter", "label=$projectImageSourceLabel")
}

docker info *> $null
if ($LASTEXITCODE -ne 0) {
    throw "Docker no tiene daemon Linux disponible. Arranca Docker Desktop o Docker Engine antes de construir imagenes."
}

Assert-BuildSafe

Invoke-NativeChecked -Command @("docker", "build", "--file", "docker/base/Dockerfile", "--tag", "tfg/robot-base:local", "--build-arg", "SOURCE_REPO_URL=$sourceRepoUrl", "--build-arg", "VCS_REF=$vcsRef", "--build-arg", "VERSION_TAG=$versionTag", ".")
Invoke-NativeChecked -Command @("docker", "build", "--file", "docker/unitree/Dockerfile", "--tag", "tfg/robot-unitree:local", "--build-arg", "BASE_IMAGE=tfg/robot-base:local", "--build-arg", "SOURCE_REPO_URL=$sourceRepoUrl", "--build-arg", "VCS_REF=$vcsRef", "--build-arg", "VERSION_TAG=$versionTag", ".")
Invoke-NativeChecked -Command @("docker", "build", "--file", "docker/dev/Dockerfile", "--tag", "tfg/robot-app-dev:local", "--build-arg", "BASE_IMAGE=tfg/robot-unitree:local", "--build-arg", "HOST_UID=$hostUid", "--build-arg", "HOST_GID=$hostGid", "--build-arg", "SOURCE_REPO_URL=$sourceRepoUrl", "--build-arg", "VCS_REF=$vcsRef", "--build-arg", "VERSION_TAG=$versionTag", ".")
Invoke-NativeChecked -Command @("docker", "build", "--file", "docker/release/Dockerfile", "--tag", "tfg/robot-release:local", "--build-arg", "BASE_IMAGE=tfg/robot-app-dev:local", "--build-arg", "SOURCE_REPO_URL=$sourceRepoUrl", "--build-arg", "VCS_REF=$vcsRef", "--build-arg", "VERSION_TAG=$versionTag", ".")
Prune-TfgDanglingImages

Write-Host "Cadena Docker local lista: robot-base, robot-unitree, robot-app-dev y robot-release."
