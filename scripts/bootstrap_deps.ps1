$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$depsRoot = if ($args.Count -gt 0) { $args[0] } else { (Join-Path $repoRoot ".deps\\unitree") }
$manifest = Join-Path $repoRoot "deps\\robot.repos"

New-Item -ItemType Directory -Force -Path $depsRoot | Out-Null
Get-Content $manifest | vcs import $depsRoot

Write-Host "Dependencias externas sincronizadas en $depsRoot"
