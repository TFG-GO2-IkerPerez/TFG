$ErrorActionPreference = "Stop"

$listenPort = 8443
$ruleName = "TFG WSL HTTPS 8443"
$wslIp = (wsl.exe -d Ubuntu -- hostname -I).Trim().Split(" ", [System.StringSplitOptions]::RemoveEmptyEntries)[0]

$currentIdentity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = New-Object Security.Principal.WindowsPrincipal($currentIdentity)
$isAdmin = $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)

if (-not $isAdmin) {
    throw "Este script requiere PowerShell ejecutado como administrador."
}

if (-not $wslIp) {
    throw "No se ha podido detectar la IP actual de WSL2."
}

Write-Output "IP WSL2 detectada: $wslIp"

netsh interface portproxy delete v4tov4 listenaddress=0.0.0.0 listenport=$listenPort | Out-Null
netsh interface portproxy add v4tov4 listenaddress=0.0.0.0 listenport=$listenPort connectaddress=$wslIp connectport=$listenPort

$existingRule = Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue
if ($existingRule) {
    Remove-NetFirewallRule -DisplayName $ruleName
}

New-NetFirewallRule `
    -DisplayName $ruleName `
    -Direction Inbound `
    -Action Allow `
    -Protocol TCP `
    -LocalPort $listenPort | Out-Null

Write-Output "Portproxy y firewall preparados."
Write-Output "Windows LAN => https://IP_DE_TU_PC:$listenPort"
