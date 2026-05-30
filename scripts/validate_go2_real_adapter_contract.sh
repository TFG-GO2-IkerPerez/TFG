#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

python_bin="${PYTHON:-$repo_root/.venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then
  python_bin="python3"
fi

"$python_bin" -m json.tool config/lab/go2_real_adapter_contract.json >/dev/null

"$python_bin" - <<'PY'
from __future__ import annotations

import json
from pathlib import Path


def expect(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(f"[FAIL] {message}")


root = Path.cwd()
contract = json.loads(
    (root / "config/lab/go2_real_adapter_contract.json").read_text(encoding="utf-8")
)
runtime_source = (
    root / "ros2_ws/src/core/task_manager/task_manager/runtime.py"
).read_text(encoding="utf-8")

expect(contract["status"] == "GUARDED_PLACEHOLDER", "estado real no es placeholder protegido")
expect(contract["default_policy"]["publish_control"] is False, "control real habilitado por defecto")
expect(contract["profiles"]["HARDWARE_SAFE_LAB"]["control_publish"] is False, "safe lab publica control")
micro = contract["profiles"]["HARDWARE_MICRO_LAB_PENDING"]
expect(micro["enabled"] is False, "micro lab no debe estar habilitado")
expect(micro["control_publish"] is False, "micro lab no debe publicar control aun")
expect(micro["limits"]["forward_m_max"] <= 0.2, "avance micro supera limite")
expect(micro["limits"]["backward_m_max"] <= 0.1, "retroceso micro supera limite")
expect(micro["limits"]["turn_deg_max"] <= 15, "giro micro supera limite")
gates = contract["activation_gates"]
expect(gates, "faltan gates de activacion")
expect(all(item["required"] for item in gates), "hay gate fisico no obligatorio")
expect(not any(item["validated"] for item in gates), "un gate fisico aparece validado sin evidencia real")
readonly_topics = contract["observed_read_only_topics"]
control_candidates = contract["control_candidates_pending_validation"]
expect(readonly_topics, "faltan topics de observabilidad")
expect(control_candidates, "faltan candidatos de control pendientes")
expect(len(readonly_topics) == len(set(readonly_topics)), "hay topics de observabilidad duplicados")
expect(len(control_candidates) == len(set(control_candidates)), "hay candidatos de control duplicados")
expect(all(item.startswith("/") for item in readonly_topics), "hay topic de observabilidad invalido")
expect(all(item.startswith("/") for item in control_candidates), "hay candidato de control invalido")
expect("/go2/front_camera/image_raw" in readonly_topics, "falta bridge host-only de camara")
expect("/api/videohub/request" in control_candidates, "falta videohub como candidato no autorizado")
expect("class UnitreeRealRuntime" in runtime_source, "falta runtime protegido")
expect('"hardware_command_sent": False' in runtime_source, "runtime no documenta ausencia de publicacion")
expect("rclpy" not in runtime_source, "placeholder real no debe incluir publisher ROS")

print("[PASS] contrato Go2 real protegido: solo lectura y gates fisicos pendientes explicitos")
PY
