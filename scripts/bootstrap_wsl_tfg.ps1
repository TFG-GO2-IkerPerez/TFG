param(
    [string]$Distro = "Ubuntu-22.04"
)

$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$drive = $repoRoot.Substring(0, 1).ToLower()
$rest = $repoRoot.Substring(2) -replace "\\", "/"
$repoRootWsl = "/mnt/$drive$rest"

$dockerSettings = Join-Path $env:APPDATA 'Docker\settings-store.json'
if (Test-Path $dockerSettings) {
    $json = Get-Content $dockerSettings -Raw | ConvertFrom-Json
    $json.IntegratedWslDistros = @($json.IntegratedWslDistros + $Distro | Select-Object -Unique)
    $json | ConvertTo-Json -Depth 100 | Set-Content $dockerSettings
}

$dockerDesktop = "C:\Program Files\Docker\Docker\Docker Desktop.exe"
if (Test-Path $dockerDesktop) {
    Stop-Process -Name "Docker Desktop" -Force -ErrorAction SilentlyContinue
    Start-Process $dockerDesktop
    Start-Sleep -Seconds 20
}

$ghToken = $env:GH_TOKEN
if (-not $ghToken) {
    $ghToken = $env:GITHUB_TOKEN
}

$sudoPassword = $env:TFG_SUDO_PASSWORD

$previousWslEnv = $env:WSLENV
$wslEnvParts = @()
if ($previousWslEnv) {
    $wslEnvParts = @($previousWslEnv -split ':')
}

if ($ghToken) {
    $env:GH_TOKEN = $ghToken
    if ($wslEnvParts -notcontains 'GH_TOKEN/u') {
        $wslEnvParts = @('GH_TOKEN/u') + $wslEnvParts
    }
}

if ($sudoPassword) {
    $env:TFG_SUDO_PASSWORD = $sudoPassword
    if ($wslEnvParts -notcontains 'TFG_SUDO_PASSWORD/u') {
        $wslEnvParts = @('TFG_SUDO_PASSWORD/u') + $wslEnvParts
    }
}

if ($wslEnvParts.Count -gt 0) {
    $env:WSLENV = ($wslEnvParts | Select-Object -Unique) -join ':'
}

$wslCommand = "cd '$repoRootWsl' && bash ./scripts/bootstrap_wsl_tfg.sh"

Write-Host "[1/4] Reiniciando subsistema WSL..."
wsl --shutdown
Write-Host "[2/4] Fijando distro objetivo: $Distro"
wsl -s $Distro
Write-Host "[3/4] Entrando en WSL y lanzando bootstrap unificado..."
wsl -d $Distro -- bash -lc $wslCommand
$exitCode = $LASTEXITCODE
Write-Host "[4/4] Bootstrap WSL finalizado con codigo $exitCode"

if ($ghToken -or $sudoPassword) {
    if ($previousWslEnv) {
        $env:WSLENV = $previousWslEnv
    }
    else {
        Remove-Item Env:\WSLENV -ErrorAction SilentlyContinue
    }
}

if ($sudoPassword) {
    Remove-Item Env:\TFG_SUDO_PASSWORD -ErrorAction SilentlyContinue
}

if ($ghToken) {
    Remove-Item Env:\GH_TOKEN -ErrorAction SilentlyContinue
}
exit $exitCode
