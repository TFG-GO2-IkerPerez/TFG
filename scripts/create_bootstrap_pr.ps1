param(
    [string]$Repository = "TFG-GO2-IkerPerez/TFG",
    [string]$Head = "promote/bootstrap-docker-migration",
    [string]$Base = "integration",
    [switch]$Draft
)

$ErrorActionPreference = "Stop"

function Resolve-GhCli {
    $command = Get-Command gh -ErrorAction SilentlyContinue
    if ($command) {
        return $command.Source
    }

    $candidates = @(
        "C:\Program Files\GitHub CLI\gh.exe",
        (Join-Path $env:LOCALAPPDATA "Programs\GitHub CLI\gh.exe")
    )

    foreach ($candidate in $candidates) {
        if (Test-Path $candidate) {
            return $candidate
        }
    }

    throw "GitHub CLI 'gh' no esta disponible. Instalalo o anadelo al PATH antes de continuar."
}

$ghCli = Resolve-GhCli

& $ghCli auth status *> $null
if ($LASTEXITCODE -ne 0) {
    throw "GitHub CLI esta instalado pero no autenticado. Ejecuta 'gh auth login' y repite."
}

$body = @'
## Resumen

- migra el repo oficial a layout `ros2_ws`
- anade Docker, Compose, CI, GHCR y validaciones
- fija contratos ROS 2 iniciales y mocks
- deja WSL/Jazzy fuera del snapshot oficial compartido

## Evidencia local

- `pre-commit run --all-files`
- `python tools/pre_push_check.py`
- `scripts/validate_repo.ps1`

## Pendiente tras merge

- aplicar branch protection
- validar publicacion GHCR desde `integration`
- preparar Ubuntu 22.04 nativo para `hw`
'@

$ghArgs = @(
    "pr", "create",
    "--repo", $Repository,
    "--base", $Base,
    "--head", $Head,
    "--title", "Bootstrap Docker, ROS 2 Humble y CI",
    "--body", $body
)

if ($Draft) {
    $ghArgs += "--draft"
}

& $ghCli @ghArgs
exit $LASTEXITCODE
