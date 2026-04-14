$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$venvPath = Join-Path $repoRoot ".venv"
$pythonExe = Join-Path $venvPath "Scripts\python.exe"

if (-not (Test-Path $pythonExe)) {
    if (Test-Path $venvPath) {
        Remove-Item -Recurse -Force $venvPath
    }
    py -3 -m venv --upgrade-deps $venvPath
}

& $pythonExe -m pip install --upgrade pip
& $pythonExe -m pip install -r (Join-Path $repoRoot "requirements-dev.txt") pre-commit
& $pythonExe -m pre_commit install --hook-type pre-commit --hook-type pre-push

$env:TFG_REPO_ROOT = $repoRoot
& (Join-Path $PSScriptRoot "build_docker_stack.ps1")

Write-Host "Entorno host listo en $venvPath"
Write-Host "Hooks instalados: pre-commit y pre-push"
Write-Host "Imagenes Docker locales listas"
Write-Host "Siguiente paso: .\\scripts\\run_mock_stack.ps1"
