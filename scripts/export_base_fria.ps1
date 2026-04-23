param(
    [string]$Target = "C:\TFG\base fria"
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent (Split-Path -Parent $PSCommandPath)
$Source = Join-Path $RepoRoot "base fria"

if (-not (Test-Path -LiteralPath $Source)) {
    throw "No existe la base fria versionada: $Source"
}

New-Item -ItemType Directory -Force -Path $Target | Out-Null
Copy-Item -LiteralPath (Join-Path $Source "00-preparar-acceso.sh") -Destination (Join-Path $Target "00-preparar-acceso.sh") -Force
Copy-Item -LiteralPath (Join-Path $Source "01-instalar-stack-tfg.sh") -Destination (Join-Path $Target "01-instalar-stack-tfg.sh") -Force
Copy-Item -LiteralPath (Join-Path $Source "tfg-cold-ssh.sh") -Destination (Join-Path $Target "tfg-cold-ssh.sh") -Force
Copy-Item -LiteralPath (Join-Path $Source "tfg-cold-start-v2.sh") -Destination (Join-Path $Target "tfg-cold-start-v2.sh") -Force
Copy-Item -LiteralPath (Join-Path $Source "README.md") -Destination (Join-Path $Target "README.md") -Force

Write-Host "[PASS] Base fria exportada"
Write-Host "Origen:  $Source"
Write-Host "Destino: $Target"
