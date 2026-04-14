param(
    [string]$Repository = "TFG-GO2-IkerPerez/TFG",
    [string]$Head = "promote/bootstrap-docker-migration",
    [string]$Base = "integration",
    [switch]$Draft
)

$ErrorActionPreference = "Stop"

if (-not (Get-Command gh -ErrorAction SilentlyContinue)) {
    throw "GitHub CLI 'gh' no esta instalado. Instala GitHub CLI y ejecuta gh auth login."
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

& gh @ghArgs
exit $LASTEXITCODE
