$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot

Get-ChildItem -Path $repoRoot -Recurse -Directory -Force |
    Where-Object { $_.Name -in @("__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache") } |
    Remove-Item -Recurse -Force -ErrorAction SilentlyContinue

$preCommitCache = Join-Path $repoRoot "var\cache\pre-commit"
if (Test-Path $preCommitCache) {
    Remove-Item -LiteralPath $preCommitCache -Recurse -Force -ErrorAction SilentlyContinue
}

Get-ChildItem -Path $repoRoot -Recurse -File -Force |
    Where-Object { $_.Extension -in @(".pyc", ".pyo", ".pyd") } |
    Remove-Item -Force -ErrorAction SilentlyContinue

Write-Host "Caches y artefactos temporales eliminados."
