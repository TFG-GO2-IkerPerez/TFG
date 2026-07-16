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

import yaml


def expect(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(f"[FAIL] {message}")


root = Path.cwd()
contract = json.loads(
    (root / "config/lab/go2_real_adapter_contract.json").read_text(encoding="utf-8")
)
micro_area = yaml.safe_load(
    (root / "config/lab/go2_lab_micro_area.yaml").read_text(encoding="utf-8")
)["physical_area"]
runtime_source = (
    root / "ros2_ws/src/core/task_manager/task_manager/runtime.py"
).read_text(encoding="utf-8")

expect(contract["status"] == "IMPLEMENTED_GATED_ADAPTER", "estado real no es adaptador gated implementado")
expect(contract["version"] == "2026.07.go2-real-adapter-contract-v6", "version contrato Go2 inesperada")
expect(contract["default_policy"]["publish_control"] is False, "control real habilitado por defecto")
expect(contract["profiles"]["HARDWARE_SAFE_LAB"]["control_publish"] is False, "safe lab publica control")
micro = contract["profiles"]["HARDWARE_MICRO_LAB"]
expect(micro["enabled_by"] == "TFG_GO2_REAL_MOTION_ENABLE=1", "micro lab no tiene flag explicito")
expect(micro["control_publish"] == "depends_on_TFG_GO2_COMMAND_TRANSPORT", "micro lab no depende del transporte")
expect(micro["limits"]["forward_m_max"] <= 0.2, "avance micro supera limite")
expect(micro["limits"]["backward_m_max"] <= 0.1, "retroceso micro supera limite")
expect(micro["limits"]["turn_deg_max"] <= 15, "giro micro supera limite")
expect(micro_area["size_m"] == {"x": 3.0, "y": 3.0}, "area fisica inicial no es 3 x 3 m")
expect(
    micro_area["initial_active_subzone_m"]["x"] == 1.2
    and micro_area["initial_active_subzone_m"]["y"] == 1.2,
    "subzona central inicial no es 1.2 x 1.2 m",
)
expect(
    micro_area["mapping_policy"]["mode"] == "adaptive_after_validation",
    "politica de mapeado real no es adaptativa tras validacion",
)
gates = contract["activation_gates"]
expect(gates, "faltan gates de activacion")
expect(all(item["required"] for item in gates), "hay gate fisico no obligatorio")
expect(not any(item["validated"] for item in gates), "un gate fisico aparece validado sin evidencia real")
readonly_topics = contract["observed_read_only_topics"]
readonly_types = contract["observed_read_only_topic_types"]
control_candidates = contract["control_candidates_for_bridge"]
expect(readonly_topics, "faltan topics de observabilidad")
expect(control_candidates, "faltan candidatos de control pendientes")
expect(len(readonly_topics) == len(set(readonly_topics)), "hay topics de observabilidad duplicados")
expect(set(readonly_types) == set(readonly_topics), "tipos read-only no cubren exactamente la lista de topics")
expect(all("/msg/" in value for value in readonly_types.values()), "hay tipo read-only invalido")
expect(len(control_candidates) == len(set(control_candidates)), "hay candidatos de control duplicados")
expect(all(item.startswith("/") for item in readonly_topics), "hay topic de observabilidad invalido")
expect(all(item.startswith("/") for item in control_candidates), "hay candidato de control invalido")
expect("/go2/front_camera/image_raw" in readonly_topics, "falta bridge host-only de camara")
expect("/api/videohub/request" in control_candidates, "falta videohub como candidato no autorizado")
expect("/tfg/go2/high_level_command" in control_candidates, "falta topico puente TFG Go2")
ros2_transport = contract["command_transport"]["options"]["ros2_topic"]
expect(
    ros2_transport["required_env"]["TFG_GO2_ALLOW_SUPERVISED_PUBLISH"] == "1",
    "ros2_topic no exige autorizacion supervisada",
)
expect(
    "Only /tfg/go2/high_level_command" in ros2_transport["topic_policy"],
    "ros2_topic no restringe el bridge fijo",
)
expect("class UnitreeRealRuntime" in runtime_source, "falta runtime protegido")
expect("TFG_GO2_COMMAND_TRANSPORT" in runtime_source, "runtime no expone transporte gated")
expect("TFG_GO2_ALLOW_SUPERVISED_PUBLISH" in runtime_source, "runtime no exige flag de publish supervisado")
expect("TFG_GO2_GATE_REPORT_PATH" in runtime_source, "runtime no exige informe de gates presencial")
expect("rclpy" not in runtime_source, "runtime real no debe incluir publisher ROS directo")

print("[PASS] contrato Go2 real gated: lectura por defecto y perfiles fisicos activables por flags")
PY
