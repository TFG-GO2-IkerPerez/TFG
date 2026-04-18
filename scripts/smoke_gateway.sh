#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
python_bin="$repo_root/.venv/bin/python"
export VOICE_GATEWAY_SMOKE_URL="${VOICE_GATEWAY_SMOKE_URL:-http://127.0.0.1:8000/api/health}"

if [[ -x "$python_bin" ]]; then
  "$python_bin" - <<'PY'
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
PY
else
  python3 - <<'PY'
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
PY
fi
