#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

python_bin="${PYTHON:-$repo_root/.venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then
  python_bin="python3"
fi

export PYTHONPATH="$repo_root/ros2_ws/src/apps/control_center:$repo_root/tools:${PYTHONPATH:-}"

"$python_bin" - <<'PY'
from __future__ import annotations

from control_center.app import create_app
from control_center.supervisor import ControlCenterSupervisor
from tests.asgi_client import ASGISyncClient


def fail(message: str) -> None:
    raise SystemExit(f"[FAIL] {message}")


client = ASGISyncClient(create_app(ControlCenterSupervisor(network_probes_enabled=False)))
response = client.get("/api/control/resources")
if response.status_code != 200:
    fail(f"/api/control/resources devolvio HTTP {response.status_code}: {response.text}")

payload = response.json()
if payload.get("schema") != "tfg.control_center.resources.v1":
    fail(f"schema inesperado: {payload.get('schema')}")

policy = payload.get("policy", {})
if policy.get("gpu_reset_allowed") is not False:
    fail(f"politica peligrosa de reset GPU: {policy}")
if policy.get("shutdown_action") != "terminate_owned_processes_only":
    fail(f"politica de cierre inesperada: {policy}")
if policy.get("cloud_required") is not False:
    fail(f"recursos no deben depender de cloud: {policy}")

ram = payload.get("ram", {})
if not isinstance(ram, dict) or "available" not in ram:
    fail(f"RAM no reportada correctamente: {ram}")

gpu = payload.get("gpu", {})
if not isinstance(gpu, dict) or "available" not in gpu:
    fail(f"GPU no reportada correctamente: {gpu}")

if gpu.get("available"):
    devices = gpu.get("devices") or []
    first = devices[0] if devices else {}
    print(
        "[PASS] GPU watchdog: "
        f"{first.get('name', 'GPU')} "
        f"{first.get('memory_used_mib', '?')}/"
        f"{first.get('memory_total_mib', '?')} MiB"
    )
else:
    print(f"[PASS] GPU watchdog disponible con GPU no accesible: {gpu.get('error', 'sin error')}")
PY
