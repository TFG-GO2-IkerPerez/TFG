#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

export TFG_REPO_ROOT="$repo_root"
export VOICE_GATEWAY_TRANSCRIBER="${VOICE_GATEWAY_TRANSCRIBER:-mock}"
export VOICE_GATEWAY_USE_ROS_ORCHESTRATOR="0"
export PYTHONPATH="$repo_root/ros2_ws/src/apps/voice_gateway:$repo_root/ros2_ws/src/core/intent_parser:$repo_root/ros2_ws/src/core/safety_supervisor:$repo_root/ros2_ws/src/core/task_manager:$repo_root/ros2_ws/src/mocks/mock_hw:${PYTHONPATH:-}"

python_bin="${PYTHON:-$repo_root/.venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then
  python_bin="python3"
fi

"$repo_root/scripts/smoke_hri_contract_integrity.sh" >/tmp/tfg_hri_contract_integrity.log
"$repo_root/scripts/smoke_hri_dialogue_scenarios.sh" >/tmp/tfg_hri_dialogue_scenarios.log
"$repo_root/scripts/smoke_hri_dialogue_playbooks.sh" >/tmp/tfg_hri_dialogue_playbooks.log
"$repo_root/scripts/smoke_hri_dialogue_handoff.sh" >/tmp/tfg_hri_dialogue_handoff.log
"$repo_root/scripts/smoke_hri_semantic_schema.sh" >/tmp/tfg_hri_semantic_schema.log
"$repo_root/scripts/smoke_hri_coverage_matrix.sh" >/tmp/tfg_hri_coverage_matrix.log
"$repo_root/scripts/smoke_hri_session_lifecycle.sh" >/tmp/tfg_hri_session_lifecycle.log
"$repo_root/scripts/smoke_hri_utterance_eval.sh" >/tmp/tfg_hri_utterance_eval.log
"$repo_root/scripts/validate_go2_real_adapter_contract.sh" >/tmp/tfg_go2_real_adapter_contract.log
"$repo_root/scripts/smoke_go2_lab_gate_evidence.sh" >/tmp/tfg_go2_lab_gate_evidence.log
"$repo_root/scripts/smoke_go2_lab_observability_record.sh" >/tmp/tfg_go2_lab_observability_record.log
"$repo_root/scripts/smoke_go2_physical_stop_protocol.sh" >/tmp/tfg_go2_physical_stop_protocol.log
"$repo_root/scripts/smoke_go2_lab_readiness_report.sh" >/tmp/tfg_go2_lab_readiness_report.log
"$repo_root/scripts/audit_hri_project_phases.sh" >/tmp/tfg_hri_project_phase_audit.log
"$repo_root/scripts/smoke_hri_user_study_protocol.sh" >/tmp/tfg_hri_user_study_protocol.log
"$repo_root/scripts/smoke_hri_user_study_analysis.sh" >/tmp/tfg_hri_user_study_analysis.log
"$repo_root/scripts/audit_final_delivery_pack.sh" >/tmp/tfg_final_delivery_pack.log

"$python_bin" - <<'PY'
from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path

from fastapi.testclient import TestClient
from voice_gateway.app import create_app
from voice_gateway.config import get_settings


def build_client(tmp_name: str, *, hardware: bool = False) -> TestClient:
    if hardware:
        os.environ["TFG_TARGET_MODE"] = "HARDWARE"
        os.environ["TFG_GO2_REAL_MOTION_ENABLE"] = "0"
    else:
        os.environ["TFG_TARGET_MODE"] = "SIMULATION"
        os.environ["TFG_GO2_REAL_MOTION_ENABLE"] = "0"

    root = Path(os.environ["TFG_REPO_ROOT"])
    settings = replace(
        get_settings(),
        transcriber_backend="mock",
        use_ros_orchestrator=False,
        command_log_path=root / "var" / "baseline_smoke" / tmp_name / "command_log.jsonl",
        activity_root=root / "var" / "baseline_smoke" / tmp_name / "activity",
        diagnostics_root=root / "var" / "baseline_smoke" / tmp_name / "diagnostics",
        activity_recent_limit=5,
    )
    return TestClient(create_app(settings))


def expect(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(f"[FAIL] {message}")


sim = build_client("simulation", hardware=False)
health = sim.get("/api/health").json()
expect(health["deployment_profile"] == "SIMULATION", "perfil SIMULATION no activo")

contract = sim.get("/api/action-contract").json()
actions = {item["action"] for item in contract["actions"]}
required = {
    "stop",
    "report_status",
    "take_snapshot",
    "move_forward",
    "go_to_pose",
    "explore_environment",
    "pick_marker_object",
    "emergency_abort_to_safe_zone",
}
expect(required.issubset(actions), f"faltan acciones del contrato: {sorted(required - actions)}")
expect(contract["assistant_capabilities_endpoint"] == "/api/assistant-capabilities", "falta endpoint capacidades")

capabilities = sim.get("/api/assistant-capabilities").json()
groups = {item["id"] for item in capabilities["groups"]}
expect({"conversation", "safety", "vision", "navigation", "manipulation"}.issubset(groups), "grupos HRI incompletos")
expect(capabilities["operation_model"]["closed_world"] is True, "modelo no cerrado")
expect("bottle" in capabilities["objects"], "ontologia sin botella")

graph = sim.get("/api/assistant-graph").json()
formal_states = graph["formal_state_model"]["states"]
expect(graph["formal_state_model"]["initial"] == "asking_goal", "estado inicial formal incorrecto")
expect("emergency_stopped" in graph["formal_state_model"]["terminal_states"], "grafo sin terminal de emergencia")
expect(set(formal_states).issubset(graph["contexts"]), "faltan estados formales en contexts")
for context_id, node in graph["contexts"].items():
    for target in node.get("next", []):
        expect(target in graph["contexts"], f"transicion colgante: {context_id} -> {target}")
for state, aliases in graph["state_aliases"].items():
    expect(state in graph["contexts"], f"alias desde estado inexistente: {state}")
    for alias in aliases.split("|"):
        expect(alias in graph["contexts"], f"alias colgante: {state} -> {alias}")

hello = sim.post("/api/dialogue-turn", json={"text": "hola robot, quien eres", "session_id": "baseline-hello"}).json()
expect(hello["graph_node"] == "free_conversation", "saludo no entra en conversacion")
expect(hello["command"] is None, "saludo no debe producir comando ROS")

capabilities_turn = sim.post("/api/dialogue-turn", json={"text": "explica tus capacidades", "session_id": "baseline-capabilities"}).json()
expect(capabilities_turn["formal_state"] == "asking_goal", "capacidades no exponen estado formal esperado")
expect(capabilities_turn["blocked"] is False, "capacidades no deben bloquearse")
expect(capabilities_turn["command"] is None, "capacidades no deben generar comando ROS")
expect("robot, busca el cubo blando" in capabilities_turn["suggested_replies"], "capacidades sim no recomiendan kit portable")
expect("robot, inspecciona el cono naranja" in capabilities_turn["suggested_replies"], "capacidades sim no recomiendan cono portable")

object_recommendation = sim.post("/api/dialogue-turn", json={"text": "que hago con la botella verde", "session_id": "baseline-object-rec"}).json()
expect(object_recommendation["object_class"] == "bottle", "recomendacion sobre botella no usa ontologia")
expect(object_recommendation["formal_state"] == "suggesting_affordances", "botella no expone estado formal de affordances")
expect(object_recommendation["candidate_action"] == "object_affordance_menu", "botella no abre menu de affordances")
expect("push" in object_recommendation["object_blocked_actions"], "botella no mantiene push bloqueado")
object_followup = sim.post("/api/dialogue-turn", json={"text": "ahora empujala", "session_id": "baseline-object-rec"}).json()
expect(object_followup["object_class"] == "bottle", "seguimiento contextual no conserva botella")
expect(object_followup["blocked"] is True, "seguimiento contextual de botella no bloquea push")
zone_recommendation = sim.post("/api/dialogue-turn", json={"text": "que hago en la zona de carga", "session_id": "baseline-zone-rec"}).json()
expect(zone_recommendation["object_class"] == "charging_station", "zona de carga no usa affordance de zona")
expect("go_to_charging_station" in zone_recommendation["object_allowed_actions"], "zona de carga sin navegacion permitida")

bottle = sim.post("/api/dialogue-turn", json={"text": "robot, empuja la botella verde", "session_id": "baseline-bottle"}).json()
expect(bottle["blocked"] is True, "empujar botella debe bloquearse")
expect(bottle["command"] is None, "botella bloqueada no debe generar comando")

ball = sim.post("/api/dialogue-turn", json={"text": "robot, empuja la pelota naranja", "session_id": "baseline-ball"}).json()
expect(ball["candidate_command_text"] == "robot, avanza 20 centimetros", "pelota no genera micro-candidato esperado")
expect(ball["execution_ready"] is True, "micro-candidato simulado deberia estar listo")

recommend_sim = sim.post("/api/dialogue-turn", json={"text": "recomiendame una tarea", "session_id": "baseline-rec-sim"}).json()
expect("robot, busca el cubo blando" in recommend_sim["suggested_replies"], "simulacion no recomienda cubo blando")
expect("robot, inspecciona el cono naranja" in recommend_sim["suggested_replies"], "simulacion no recomienda cono portable")

hw = build_client("hardware", hardware=True)
recommend_hw = hw.post("/api/dialogue-turn", json={"text": "recomiendame una tarea", "session_id": "baseline-rec-hw"}).json()
expect("laboratorio real seguro" in recommend_hw["spoken_response"].lower(), "hardware no explica modo seguro")
expect("robot, captura camara externa" in recommend_hw["suggested_replies"], "hardware no recomienda camara")
expect("robot, explora el laboratorio" not in recommend_hw["suggested_replies"], "hardware no debe recomendar exploracion")

micro = hw.post("/api/preview-command", json={"text": "robot, avanza 20 centimetros", "source": "baseline"}).json()
expect(micro["command"]["action"] == "move_forward", "micro-movimiento no se reconoce")
expect(micro["safety"]["allowed"] is False, "micro-movimiento hardware seguro debe bloquearse")

print("[PASS] baseline HRI estable: contratos, grafo formal, capacidades, dialogo y perfil hardware seguro validados")
PY
