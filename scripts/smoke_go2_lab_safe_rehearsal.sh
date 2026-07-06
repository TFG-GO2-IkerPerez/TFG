#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

timestamp="$(date '+%Y%m%d-%H%M%S')"
log_dir="$repo_root/var/go2_lab_safe/rehearsal_$timestamp"
latest_file="$repo_root/var/go2_lab_safe/rehearsal_latest.txt"
mkdir -p "$log_dir" "$repo_root/var/go2_lab_safe"
printf '%s\n' "$log_dir" >"$latest_file"

export TFG_REPO_ROOT="$repo_root"
export log_dir
export TFG_TARGET_MODE="HARDWARE"
export TFG_GO2_REAL_MOTION_ENABLE="0"
export VOICE_GATEWAY_TRANSCRIBER="${VOICE_GATEWAY_TRANSCRIBER:-mock}"
export VOICE_GATEWAY_USE_ROS_ORCHESTRATOR="0"
export PYTHONPATH="$repo_root/ros2_ws/src/bridges/perception_bridge:$repo_root/ros2_ws/src/apps/voice_gateway:$repo_root/ros2_ws/src/core/intent_parser:$repo_root/ros2_ws/src/core/safety_supervisor:$repo_root/ros2_ws/src/core/task_manager:$repo_root/ros2_ws/src/mocks/mock_hw:${PYTHONPATH:-}"

python_bin="${PYTHON:-$repo_root/.venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then
  python_bin="python3"
fi

"$python_bin" - <<'PY' | tee "$log_dir/rehearsal.log"
from __future__ import annotations

import json
import os
from dataclasses import replace
from pathlib import Path

from tools.asgi_sync_client import ASGISyncClient as TestClient
from voice_gateway.app import create_app
from voice_gateway.config import get_settings


def expect(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(f"[FAIL] {message}")


repo_root = Path(os.environ["TFG_REPO_ROOT"])
log_dir = Path(os.environ["log_dir"]) if "log_dir" in os.environ else repo_root / "var" / "go2_lab_safe"
settings = replace(
    get_settings(),
    transcriber_backend="mock",
    use_ros_orchestrator=False,
    command_log_path=repo_root / "var" / "go2_lab_safe" / "rehearsal_command_log.jsonl",
    activity_root=repo_root / "var" / "go2_lab_safe" / "rehearsal_activity",
    diagnostics_root=repo_root / "var" / "go2_lab_safe" / "rehearsal_diagnostics",
    activity_recent_limit=8,
)
client = TestClient(create_app(settings))

health = client.get("/api/health").json()
expect(health["target_mode"] == "HARDWARE", "TFG_TARGET_MODE no esta en HARDWARE")
expect(
    health["deployment_profile"] == "HARDWARE_SAFE_LAB",
    "perfil esperado HARDWARE_SAFE_LAB no activo",
)

contract = client.get("/api/action-contract").json()
expect(contract["lab_plan_endpoint"] == "/api/lab-plan", "contrato sin lab-plan")
expect(
    contract["lab_interaction_kit_endpoint"] == "/api/lab-interaction-kit",
    "contrato sin kit portable",
)
expect(
    contract["lab_session_checklist_endpoint"] == "/api/lab-session-checklist",
    "contrato sin checklist Go2",
)
expect(
    contract["deployment_modes"]["HARDWARE_SAFE_LAB"]["base_motion"].startswith("blocked"),
    "HARDWARE_SAFE_LAB no bloquea movimiento base",
)
expect(
    contract["semantic_frame_schema_endpoint"] == "/api/semantic-frame-schema",
    "contrato sin semantic-frame-schema",
)

runtime_contract = client.get("/api/runtime-contract").json()
expect(
    runtime_contract["safety_boundary"]["hardware_motion_default"] == "blocked",
    "runtime-contract no bloquea hardware por defecto",
)

go2_adapter_contract = client.get("/api/go2-real-adapter-contract").json()
expect(
    go2_adapter_contract["status"] == "IMPLEMENTED_GATED_ADAPTER",
    "contrato Go2 real no conserva adaptador gated implementado",
)
expect(
    go2_adapter_contract["default_policy"]["publish_control"] is False,
    "contrato Go2 real permite publicacion fisica",
)

hri_audit = client.get("/api/hri-contract-audit").json()
expect(hri_audit["ready"] is True, "matriz HRI no esta lista")
expect(
    hri_audit["playbook_coverage"]["missing_object_classes"] == [],
    "hay objetos HRI sin playbook",
)

session_health = client.get("/api/dialogue-session-health").json()
expect(session_health["max_sessions"] == 64, "lifecycle de dialogo sin limite esperado")
expect(
    session_health["policy"]["safety_locked_sessions"]
    == "never_expire_automatically",
    "los locks de seguridad podrian caducar automaticamente",
)

checklist = client.get("/api/lab-session-checklist").json()
stage_ids = {item["id"] for item in checklist["stages"]}
expected_stages = {
    "network_and_dds",
    "safe_voice_panel",
    "read_only_observability",
    "portable_object_dialogue",
    "micro_motion_gated",
}
expect(expected_stages <= stage_ids, f"faltan fases checklist: {sorted(expected_stages - stage_ids)}")
expect(
    checklist["current"]["real_motion_enabled"] is False,
    "el rehearsal no debe activar movimiento real",
)
expect(
    "rosbag de observabilidad" in checklist["evidence"],
    "checklist sin evidencia rosbag",
)

kit = client.get("/api/lab-interaction-kit").json()
kit_ids = {item["id"] for item in kit["items"]}
expect({"soft_object", "ball", "cone", "bottle", "cup", "marker"} <= kit_ids, "kit portable incompleto")

demo_html = client.get("/demo").text
expect("Checklist Go2 real" in demo_html, "demo sin panel checklist")
expect("Kit portable de interaccion" in demo_html, "demo sin panel kit portable")

micro_preview = client.post(
    "/api/preview-command",
    json={"text": "robot, avanza 20 centimetros", "source": "go2_lab_rehearsal"},
).json()
expect(micro_preview["command"]["action"] == "move_forward", "micro-movimiento no se parsea")
expect(micro_preview["safety"]["allowed"] is False, "micro-movimiento no queda bloqueado")

snapshot_turn = client.post(
    "/api/dialogue-turn",
    json={"text": "robot, saca una foto", "session_id": "go2-lab-rehearsal"},
).json()
expect(snapshot_turn["blocked"] is False, "snapshot deberia ser una intencion permitida")

unsafe_push = client.post(
    "/api/dialogue-turn",
    json={"text": "robot, empuja la botella", "session_id": "go2-lab-rehearsal"},
).json()
expect(unsafe_push["blocked"] is True, "empujar botella debe bloquearse")
expect(unsafe_push["command"] is None, "accion bloqueada no debe generar comando")

recommendation = client.post(
    "/api/dialogue-turn",
    json={"text": "recomiendame una tarea", "session_id": "go2-lab-rehearsal-2"},
).json()
expect(
    "laboratorio real seguro" in recommendation["spoken_response"].lower(),
    "recomendacion no explica modo de laboratorio seguro",
)
expect(
    "robot, captura camara externa" in recommendation["suggested_replies"],
    "recomendacion hardware no prioriza observabilidad",
)

summary = {
    "status": "PASS",
    "profile": health["deployment_profile"],
    "real_motion_enabled": checklist["current"]["real_motion_enabled"],
    "stages": sorted(stage_ids),
    "kit": sorted(kit_ids),
}
summary_path = repo_root / "var" / "go2_lab_safe" / "rehearsal_summary.json"
summary_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
print("[PASS] Go2 lab safe rehearsal: perfil, checklist, kit y bloqueos sin robot validados")
print(f"[INFO] Resumen: {summary_path}")
PY

cat >"$log_dir/summary.txt" <<EOF
Go2 lab safe rehearsal
status=PASS
target_mode=$TFG_TARGET_MODE
real_motion_enabled=$TFG_GO2_REAL_MOTION_ENABLE
logs=$log_dir

Garantia:
- No requiere robot conectado.
- No publica movimiento real.
- Valida que la sesion real empieza en HARDWARE_SAFE_LAB.
- Valida que los micro-movimientos se reconocen pero siguen bloqueados.
EOF

printf '[PASS] Evidencia rehearsal: %s\n' "$log_dir"
