$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $repoRoot

$sourceRepoUrl = if ($env:SOURCE_REPO_URL) { $env:SOURCE_REPO_URL } else { "https://github.com/TFG-GO2-IkerPerez/TFG" }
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

function Remove-ImageIfExists {
    param(
        [Parameter(Mandatory = $true)]
        [string]$Image
    )

    docker image inspect $Image *> $null
    if ($LASTEXITCODE -eq 0) {
        Invoke-NativeChecked -Command @("docker", "image", "rm", "-f", $Image)
    }
}

docker info *> $null
if ($LASTEXITCODE -ne 0) {
    throw "Docker no tiene daemon Linux disponible. Arranca Docker Desktop o Docker Engine antes de construir imagenes."
}

Remove-ImageIfExists -Image "tfg/robot-release:local"
Remove-ImageIfExists -Image "tfg/robot-app-dev:local"
Remove-ImageIfExists -Image "tfg/robot-unitree:local"
Remove-ImageIfExists -Image "tfg/robot-base:local"

Invoke-NativeChecked -Command @("docker", "build", "--file", "docker/base/Dockerfile", "--tag", "tfg/robot-base:local", "--build-arg", "SOURCE_REPO_URL=$sourceRepoUrl", "--build-arg", "VCS_REF=$vcsRef", "--build-arg", "VERSION_TAG=$versionTag", ".")
Invoke-NativeChecked -Command @("docker", "build", "--file", "docker/unitree/Dockerfile", "--tag", "tfg/robot-unitree:local", "--build-arg", "BASE_IMAGE=tfg/robot-base:local", "--build-arg", "SOURCE_REPO_URL=$sourceRepoUrl", "--build-arg", "VCS_REF=$vcsRef", "--build-arg", "VERSION_TAG=$versionTag", ".")
Invoke-NativeChecked -Command @("docker", "build", "--file", "docker/dev/Dockerfile", "--tag", "tfg/robot-app-dev:local", "--build-arg", "BASE_IMAGE=tfg/robot-unitree:local", "--build-arg", "HOST_UID=$hostUid", "--build-arg", "HOST_GID=$hostGid", "--build-arg", "SOURCE_REPO_URL=$sourceRepoUrl", "--build-arg", "VCS_REF=$vcsRef", "--build-arg", "VERSION_TAG=$versionTag", ".")
Invoke-NativeChecked -Command @("docker", "build", "--file", "docker/release/Dockerfile", "--tag", "tfg/robot-release:local", "--build-arg", "BASE_IMAGE=tfg/robot-app-dev:local", "--build-arg", "SOURCE_REPO_URL=$sourceRepoUrl", "--build-arg", "VCS_REF=$vcsRef", "--build-arg", "VERSION_TAG=$versionTag", ".")

Write-Host "Cadena Docker local lista: robot-base, robot-unitree, robot-app-dev y robot-release."
