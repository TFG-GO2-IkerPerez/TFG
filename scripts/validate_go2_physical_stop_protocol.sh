#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

python_bin="${PYTHON:-$repo_root/.venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then
  python_bin="python3"
fi

"$python_bin" -m json.tool config/lab/go2_physical_stop_protocol.json >/dev/null

"$python_bin" - <<'PY'
from __future__ import annotations

import json
from pathlib import Path


def expect(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(f"[FAIL] {message}")


root = Path.cwd()
protocol = json.loads(
    (root / "config/lab/go2_physical_stop_protocol.json").read_text(encoding="utf-8")
)
host_stop = (root / "scripts/stop_go2_lab_safe_voice.sh").read_text(encoding="utf-8")

expect(protocol["status"] == "DOCUMENTATION_ONLY_NO_COMMANDS", "protocolo podria ejecutar comandos")
boundary = protocol["safety_boundary"]
expect(boundary["sends_robot_commands"] is False, "protocolo envia comandos")
expect(boundary["enables_publishers"] is False, "protocolo habilita publishers")
expect(boundary["modifies_robot_cpu"] is False, "protocolo modifica CPU del robot")
expect(boundary["activation_effect"] == "none", "protocolo tiene efecto de activacion")
layers = {item["id"]: item for item in protocol["stop_layers"]}
expect(
    {"vendor_physical_stop", "host_logical_abort", "validated_runtime_stop"} <= set(layers),
    "faltan capas de parada",
)
expect(layers["vendor_physical_stop"]["kind"] == "physical", "falta parada fisica prioritaria")
expect(
    layers["host_logical_abort"]["status"] == "IMPLEMENTED_NOT_A_PHYSICAL_STOP",
    "aborto host podria confundirse con parada fisica",
)
expect(protocol["evidence_gate"] == "physical_stop_path_validated", "gate de evidencia incorrecto")
expect("NO es una parada fisica" in host_stop, "script host no avisa de su alcance")
expect("ros2 topic pub" not in host_stop, "script host publica ROS")

print("[PASS] protocolo parada Go2: tres capas documentadas y cero activacion fisica")
PY
