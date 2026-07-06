#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

export TFG_REPO_ROOT="$repo_root"
export VOICE_GATEWAY_TRANSCRIBER="${VOICE_GATEWAY_TRANSCRIBER:-mock}"
export VOICE_GATEWAY_USE_ROS_ORCHESTRATOR="0"
export PYTHONPATH="$repo_root/ros2_ws/src/bridges/perception_bridge:$repo_root/ros2_ws/src/apps/voice_gateway:$repo_root/ros2_ws/src/core/intent_parser:$repo_root/ros2_ws/src/core/safety_supervisor:$repo_root/ros2_ws/src/core/task_manager:$repo_root/ros2_ws/src/mocks/mock_hw:${PYTHONPATH:-}"

python_bin="${PYTHON:-$repo_root/.venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then
  python_bin="python3"
fi

"$python_bin" - <<'PY'
from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import os

from tools.asgi_sync_client import ASGISyncClient as TestClient
from voice_gateway.app import create_app
from voice_gateway.config import get_settings


def expect(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(f"[FAIL] {message}")


root = Path(os.environ["TFG_REPO_ROOT"])
smoke_root = (
    Path(os.getenv("TFG_SMOKE_TMP", str(root / "var" / "tmp")))
    / "tfg_hri_coverage_matrix"
)
smoke_root.mkdir(parents=True, exist_ok=True)
settings = replace(
    get_settings(),
    transcriber_backend="mock",
    use_ros_orchestrator=False,
    command_log_path=smoke_root / "command_log.jsonl",
    activity_root=smoke_root / "activity",
    diagnostics_root=smoke_root / "diagnostics",
)
client = TestClient(create_app(settings))
payload = client.get("/api/hri-contract-audit").json()
coverage = payload["playbook_coverage"]
checks = payload["readiness_checks"]
required_profiles = {
    "simulation",
    "lab_safe",
    "lab_micro",
    "lab_mapped",
    "lab_arm",
    "lab_full",
}

expect(payload["ready"] is True, "matriz HRI no esta lista")
expect(payload["external_model"] == "disabled", "un modelo externo entro en runtime")
expect(payload["total_object_classes"] >= 18, "inventario de objetos incompleto")
expect(coverage["scenario_count"] >= 25, "faltan playbooks ejecutables")
expect(not coverage["missing_object_classes"], f"objetos sin playbook: {coverage['missing_object_classes']}")
expect(not coverage["missing_contingencies"], f"contingencias sin playbook: {coverage['missing_contingencies']}")
expect(all(checks.values()), f"checks HRI incompletos: {checks}")
expect(required_profiles <= set(payload["profile_summary"]), "faltan perfiles de despliegue en auditoria HRI")
expect(
    set(payload["safety_coverage"]["required_profiles"]) == required_profiles,
    f"perfiles requeridos inesperados: {payload['safety_coverage']['required_profiles']}",
)

print(
    "[PASS] matriz HRI cerrada: "
    f"{payload['total_actions']} acciones, "
    f"{payload['total_object_classes']} objetos y "
    f"{len(coverage['covered_contingencies'])} contingencias con cobertura"
)
PY

"$python_bin" tools/export_hri_contract_audit.py --check \
  --output-dir "$repo_root/var/reports/hri_contract_audit"
printf '[PASS] evidencia exportada: %s\n' \
  "$repo_root/var/reports/hri_contract_audit/latest.md"
