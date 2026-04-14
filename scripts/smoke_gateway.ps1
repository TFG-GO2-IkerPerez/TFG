$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$pythonExe = Join-Path $repoRoot ".venv\Scripts\python.exe"
$targetUrl = if ($env:VOICE_GATEWAY_SMOKE_URL) { $env:VOICE_GATEWAY_SMOKE_URL } else { "http://127.0.0.1:8000/api/health" }

$script = @'
import json
import os
import time

import httpx

url = os.environ["VOICE_GATEWAY_SMOKE_URL"]
payload = None
last_error = None

with httpx.Client(timeout=10.0, verify=False) as client:
    for _ in range(30):
        try:
            response = client.get(url)
            response.raise_for_status()
            payload = response.json()
            break
        except Exception as exc:  # noqa: BLE001 - smoke probe must retry on startup races
            last_error = exc
            time.sleep(2)

if payload is None:
    raise SystemExit(f"Smoke probe failed: {last_error}")

if payload.get("status") != "ok":
    raise SystemExit(f"Unexpected status: {payload}")

print(json.dumps(payload, ensure_ascii=False))
'@

$env:VOICE_GATEWAY_SMOKE_URL = $targetUrl

$tempScript = Join-Path ([IO.Path]::GetTempPath()) ("tfg_smoke_" + [guid]::NewGuid().ToString("N") + ".py")
try {
    Set-Content -Path $tempScript -Value $script -Encoding utf8
    if (Test-Path $pythonExe) {
        & $pythonExe $tempScript
        exit $LASTEXITCODE
    }

    py -3 $tempScript
}
finally {
    if (Test-Path $tempScript) {
        Remove-Item -LiteralPath $tempScript -Force
    }
}
