$ErrorActionPreference = "Stop"

$dnsNames = @("localhost", "tfg-local", $env:COMPUTERNAME) |
    Where-Object { $_ -and $_.Trim() -ne "" } |
    Select-Object -Unique

$ipAddresses = @("127.0.0.1")
$ipAddresses += Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
    Where-Object {
        $_.IPAddress -notlike "127.*" -and
        $_.IPAddress -notlike "169.254.*" -and
        $_.IPAddress -notlike "172.16.*" -and
        $_.IPAddress -notlike "172.17.*" -and
        $_.IPAddress -notlike "172.18.*" -and
        $_.IPAddress -notlike "172.19.*" -and
        $_.IPAddress -notlike "172.20.*" -and
        $_.IPAddress -notlike "172.21.*" -and
        $_.IPAddress -notlike "172.22.*" -and
        $_.IPAddress -notlike "172.23.*" -and
        $_.IPAddress -notlike "172.24.*" -and
        $_.IPAddress -notlike "172.25.*" -and
        $_.IPAddress -notlike "172.26.*" -and
        $_.IPAddress -notlike "172.27.*" -and
        $_.IPAddress -notlike "172.28.*" -and
        $_.IPAddress -notlike "172.29.*" -and
        $_.IPAddress -notlike "172.30.*" -and
        $_.IPAddress -notlike "172.31.*"
    } |
    Select-Object -ExpandProperty IPAddress
$ipAddresses = $ipAddresses | Select-Object -Unique

$dnsCsv = ($dnsNames -join ",")
$ipCsv = ($ipAddresses -join ",")

Write-Output "DNS SAN: $dnsCsv"
Write-Output "IP SAN: $ipCsv"

wsl.exe -d Ubuntu -- bash -lc "export TFG_CERT_DNS_NAMES='$dnsCsv'; export TFG_CERT_IPS='$ipCsv'; cd /mnt/c/TFG && bash ./scripts/generate_https_certs_wsl.sh"
