param(
    [string]$Distro = "Ubuntu"
)

$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$drive = $repoRoot.Substring(0,1).ToLower()
$rest = $repoRoot.Substring(2) -replace "\\", "/"
$repoRootWsl = "/mnt/$drive$rest"
$command = "cd '$repoRootWsl' && ./scripts/doctor_wsl_graphics.sh"

wsl.exe -d $Distro -- bash -lc $command
exit $LASTEXITCODE
