$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$bootstrapDir = Join-Path $repoRoot "var\bootstrap"
$wheelDir = Join-Path $repoRoot "var\wheels\linux_py312"

New-Item -ItemType Directory -Force -Path $bootstrapDir | Out-Null
New-Item -ItemType Directory -Force -Path $wheelDir | Out-Null

Invoke-WebRequest -Uri "https://bootstrap.pypa.io/get-pip.py" -OutFile (Join-Path $bootstrapDir "get-pip.py")

py -3 -m pip download `
    --dest $wheelDir `
    --only-binary=:all: `
    --platform manylinux2014_x86_64 `
    --python-version 312 `
    --implementation cp `
    --abi cp312 `
    -r (Join-Path $repoRoot "requirements-dev.txt") `
    pip `
    virtualenv

Write-Host "Cache Linux listo en $wheelDir"
