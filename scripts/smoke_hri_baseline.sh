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

timestamp="$(date +%Y%m%d-%H%M%S)"
log_dir="$repo_root/var/baseline_smoke/$timestamp"
step_timeout_s="${TFG_SMOKE_STEP_TIMEOUT:-180}"
mkdir -p "$log_dir"

log() {
  printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"
}

run_step() {
  local name="$1"
  shift
  local started finished duration log_path status
  started="$(date +%s)"
  log_path="$log_dir/$name.log"
  log "INICIO: $name"
  set +e
  if command -v timeout >/dev/null 2>&1; then
    timeout --foreground -s TERM -k 5 "$step_timeout_s" "$@" >"$log_path" 2>&1
  else
    "$@" >"$log_path" 2>&1
  fi
  status=$?
  set -e
  if (( status == 0 )); then
    finished="$(date +%s)"
    duration="$((finished - started))"
    log "[PASS] $name (${duration}s) -> $log_path"
    return 0
  fi
  finished="$(date +%s)"
  duration="$((finished - started))"
  if (( status == 124 )); then
    log "[FAIL] $name timeout tras ${step_timeout_s}s -> $log_path"
  else
    log "[FAIL] $name (${duration}s, exit=$status) -> $log_path"
  fi
  tail -n 80 "$log_path" >&2 || true
  exit "$status"
}

log "Smoke baseline HRI sin robot"
log "Repo: $repo_root"
log "Logs: $log_dir"
log "Timeout por paso: ${step_timeout_s}s"

run_step "hri_contract_integrity" "$repo_root/scripts/smoke_hri_contract_integrity.sh"
run_step "hri_dialogue_scenarios" "$repo_root/scripts/smoke_hri_dialogue_scenarios.sh"
run_step "hri_dialogue_playbooks" "$repo_root/scripts/smoke_hri_dialogue_playbooks.sh"
run_step "hri_dialogue_handoff" "$repo_root/scripts/smoke_hri_dialogue_handoff.sh"
run_step "hri_semantic_schema" "$repo_root/scripts/smoke_hri_semantic_schema.sh"
run_step "hri_coverage_matrix" "$repo_root/scripts/smoke_hri_coverage_matrix.sh"
run_step "hri_session_lifecycle" "$repo_root/scripts/smoke_hri_session_lifecycle.sh"
run_step "hri_utterance_eval" "$repo_root/scripts/smoke_hri_utterance_eval.sh"
run_step "go2_real_adapter_contract" "$repo_root/scripts/validate_go2_real_adapter_contract.sh"
run_step "go2_lab_gate_evidence" "$repo_root/scripts/smoke_go2_lab_gate_evidence.sh"
run_step "go2_lab_observability_record" "$repo_root/scripts/smoke_go2_lab_observability_record.sh"
run_step "go2_physical_stop_protocol" "$repo_root/scripts/smoke_go2_physical_stop_protocol.sh"
run_step "go2_lab_readiness_report" "$repo_root/scripts/smoke_go2_lab_readiness_report.sh"
run_step "hri_project_phase_audit" "$repo_root/scripts/audit_hri_project_phases.sh"
run_step "hri_user_study_protocol" "$repo_root/scripts/smoke_hri_user_study_protocol.sh"
run_step "hri_user_study_analysis" "$repo_root/scripts/smoke_hri_user_study_analysis.sh"
run_step "final_delivery_pack" "$repo_root/scripts/audit_final_delivery_pack.sh"

"$python_bin" - <<'PY'
from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path

from tools.asgi_sync_client import ASGISyncClient as TestClient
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
contexts = graph["contexts"]
model = graph["formal_state_model"]
formal_states = set(model["states"])
terminal_states = set(model["terminal_states"])
initial_state = model["initial"]
expect(initial_state == "asking_goal", "estado inicial formal incorrecto")
expect(formal_states.issubset(contexts), "faltan estados formales en contexts")
expect(terminal_states == {"emergency_stopped"}, "terminales formales incoherentes")
expect("this JSON is not runtime authority" in model["authority"], "grafo declarativo se presenta como autoridad runtime")

for context_id, node in contexts.items():
    targets = node.get("next", [])
    expect(isinstance(targets, list), f"next no es lista: {context_id}")
    expect(len(targets) == len(set(targets)), f"transicion duplicada: {context_id}")
    for target in targets:
        expect(target in contexts, f"transicion colgante: {context_id} -> {target}")

reachable = set()
pending = [initial_state]
while pending:
    state = pending.pop()
    if state in reachable:
        continue
    reachable.add(state)
    pending.extend(
        target
        for target in contexts[state].get("next", [])
        if target in formal_states and target not in reachable
    )
expect(reachable == formal_states, f"estados formales no alcanzables: {sorted(formal_states - reachable)}")
for state in terminal_states:
    expect(contexts[state].get("next", []) == [], f"terminal con salida declarativa: {state}")

state_aliases = graph["state_aliases"]
for state in formal_states:
    primary_alias = contexts[state].get("operational_alias")
    declared = state_aliases.get(state)
    if primary_alias is None:
        expect(declared is None, f"alias sin metadata de contexto: {state}")
        continue
    expect(declared is not None, f"falta alias declarado: {state}")
    expect(declared.split("|")[0] == primary_alias, f"alias primario incoherente: {state}")
for state, declared in state_aliases.items():
    expect(state in formal_states, f"alias desde estado no formal: {state}")
    aliases = declared.split("|")
    expect(aliases and all(aliases), f"alias vacio: {state}")
    expect(len(aliases) == len(set(aliases)), f"alias duplicado: {state}")
    for alias in aliases:
        expect(alias in contexts, f"alias colgante: {state} -> {alias}")
        expect(alias not in formal_states, f"estado formal usado como alias: {alias}")

completion = contexts["task_completed"]
expect("task_completed" not in terminal_states, "completado no debe cerrar el dialogo")
expect("new_task" in completion["suggestions"], "completado no ofrece nueva tarea")
expect("asking_goal" in completion["next"], "completado no vuelve a seleccion de tarea")
emergency = contexts["emergency_stopped"]
release_actions = set(model["terminal_release_actions"]["emergency_stopped"])
expect(emergency["next"] == [], "emergencia no puede tener transicion normal")
expect("operational_alias" not in emergency, "emergencia no puede usar alias de tarea completada")
expect("emergency_stopped" not in state_aliases, "emergencia conserva alias operacional")
expect(release_actions == {"dialogue_reset", "cancel"}, "salidas explicitas de emergencia incompletas")
expect(release_actions.issubset(emergency["suggestions"]), "reset/cancel no expuestos en emergencia")

hello = sim.post("/api/dialogue-turn", json={"text": "hola robot, quien eres", "session_id": "baseline-hello"}).json()
expect(hello["graph_node"] == "free_conversation", "saludo no entra en conversacion")
expect(hello["command"] is None, "saludo no debe producir comando ROS")

capabilities_turn = sim.post("/api/dialogue-turn", json={"text": "explica tus capacidades", "session_id": "baseline-capabilities"}).json()
expect(capabilities_turn["formal_state"] == "asking_goal", "capacidades no exponen estado formal esperado")
expect(capabilities_turn["blocked"] is False, "capacidades no deben bloquearse")
expect(capabilities_turn["command"] is None, "capacidades no deben generar comando ROS")
expect("mira alrededor" in capabilities_turn["suggested_replies"], "capacidades sim no recomiendan inventario inicial")
expect("robot, explora el laboratorio" in capabilities_turn["suggested_replies"], "capacidades sim no recomiendan scan-first")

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
expect(ball["candidate_command_text"] == "robot, empuja la pelota naranja", "pelota no genera candidato push esperado")
expect(ball["command"]["action"] == "push_object", "pelota debe generar push_object")
expect(ball["execution_ready"] is True, "candidato simulado deberia estar listo")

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

log "[PASS] smoke_hri_baseline completado. Logs: $log_dir"
