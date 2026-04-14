$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$windowsActivityRoot = Join-Path $repoRoot "var\voice_gateway_activity"
New-Item -ItemType Directory -Force -Path $windowsActivityRoot | Out-Null

Write-Output "Sincronizando layout nativo de WSL..."
wsl.exe -d Ubuntu -u tfg -- bash -lc "cd /mnt/c/TFG && ./scripts/setup_wsl_home_layout.sh" | Out-Host

Write-Output "Regenerando certificados HTTPS locales..."
powershell -ExecutionPolicy Bypass -File (Join-Path $repoRoot "scripts\generate_https_certs_wsl.ps1") | Out-Host

Write-Output "Parando procesos anteriores del stack..."
wsl.exe -d Ubuntu -u tfg -- bash -lc "pkill -f 'voice_gateway.app:app' || true; pkill -f 'task_manager.ros_orchestrator' || true" | Out-Null

$wslArgs = "-d Ubuntu -u tfg -- bash -lc `"cd /home/tfg/TFG/repo && export VOICE_GATEWAY_ACTIVITY_ROOT=/mnt/c/TFG/var/voice_gateway_activity && ./scripts/run_voice_stack_ros_wsl.sh`""
Write-Output "Lanzando stack ROS + HTTPS en WSL..."
Start-Process -FilePath wsl.exe -ArgumentList $wslArgs -WindowStyle Hidden | Out-Null

Write-Output "Esperando health check local..."
$healthJson = $null
for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Seconds 1
    try {
        $healthJson = curl.exe -sk https://localhost:8443/api/health
        if ($LASTEXITCODE -eq 0 -and $healthJson) {
            break
        }
    } catch {
    }
}

if (-not $healthJson) {
    throw "El gateway HTTPS no ha respondido en https://localhost:8443/api/health"
}

$health = $healthJson | ConvertFrom-Json
Write-Output "Health local OK: $($health.status) | ASR=$($health.transcriber) | ROS=$($health.ros_orchestrator)"

Write-Output "Ejecutando smoke test de texto..."
$smokePayloadPath = Join-Path $env:TEMP "voice_gateway_launcher_smoke.json"
'{"text":"robot, estado","auto_confirm":false,"source":"launcher_smoke"}' | Set-Content -Path $smokePayloadPath -NoNewline
$smokeJson = curl.exe -sk -X POST https://localhost:8443/api/text-command -H "Content-Type: application/json" --data-binary "@$smokePayloadPath"
Remove-Item $smokePayloadPath -Force -ErrorAction SilentlyContinue
if (-not $smokeJson) {
    throw "El smoke test de texto no devolvio respuesta."
}
$smoke = $smokeJson | ConvertFrom-Json

Write-Output "Verificando feed de actividad..."
$recentJson = curl.exe -sk "https://localhost:8443/api/activity/recent?limit=3"
if (-not $recentJson) {
    throw "El endpoint de actividad no devolvio respuesta."
}
$recent = $recentJson | ConvertFrom-Json

Write-Output "Publicando URL por Tailscale..."
$tailscaleOutput = powershell -ExecutionPolicy Bypass -File (Join-Path $repoRoot "scripts\publish_tailscale_gateway.ps1")
$tailscaleOutput | Out-Host
$tailscaleUrl = ($tailscaleOutput | Where-Object { $_ -match '^https://.+/$' } | Select-Object -First 1)
if (-not $tailscaleUrl) {
    $tailscaleUrl = "https://<tu-dns-de-tailscale>/"
}

Write-Output ""
Write-Output "Resumen final"
Write-Output "------------"
Write-Output "URL movil: $tailscaleUrl"
Write-Output "Health local: https://localhost:8443/api/health"
Write-Output "Actividad reciente local: https://localhost:8443/api/activity/recent?limit=10"
Write-Output "Carpeta de audios y payloads: $windowsActivityRoot"
Write-Output "Ultimo transcript de smoke: $($smoke.transcription.transcript)"
Write-Output "Eventos recientes detectados: $($recent.items.Count)"
