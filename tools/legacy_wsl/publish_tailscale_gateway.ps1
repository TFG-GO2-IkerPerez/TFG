$ErrorActionPreference = "Stop"

$status = tailscale.exe status --json | ConvertFrom-Json
$dnsName = ""
if ($status.Self -and $status.Self.DNSName) {
    $dnsName = $status.Self.DNSName.TrimEnd(".")
}

if (-not $dnsName) {
    throw "No se ha podido resolver el DNSName de Tailscale."
}

$healthUrl = "https://$dnsName/api/health"

Write-Output "Configurando Tailscale Serve hacia https://localhost:8443 ..."
tailscale.exe serve --bg https+insecure://localhost:8443 | Out-Null

Write-Output "URL Tailscale disponible:"
Write-Output "https://$dnsName/"
Write-Output ""
Write-Output "Health check:"
curl.exe --connect-timeout 10 $healthUrl
