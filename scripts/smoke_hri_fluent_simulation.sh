#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

export TFG_REPO_ROOT="$repo_root"
export VOICE_GATEWAY_TRANSCRIBER="mock"
export VOICE_GATEWAY_USE_ROS_ORCHESTRATOR="0"
export PYTHONPATH="$repo_root/ros2_ws/src/bridges/perception_bridge:$repo_root/ros2_ws/src/apps/voice_gateway:$repo_root/ros2_ws/src/core/intent_parser:$repo_root/ros2_ws/src/core/safety_supervisor:$repo_root/ros2_ws/src/core/task_manager:$repo_root/ros2_ws/src/mocks/mock_hw:${PYTHONPATH:-}"

python_bin="${PYTHON:-$repo_root/.venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then
  python_bin="python3"
fi

"$python_bin" - <<'PY'
from __future__ import annotations

import json
import os
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from intent_parser import RuleIntentParser
from tools.asgi_sync_client import ASGISyncClient
from voice_gateway import semantic_interpreter as semantic_module
from voice_gateway.app import create_app
from voice_gateway.config import get_settings


NATURAL_RECOVERY = "recuperate hacia la posicion inicial"
LOCAL_ENDPOINT = "http://127.0.0.1:9/v1/chat/completions"


def expect(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(f"[FAIL] {message}")


def candidate(
    intent: str,
    action: str,
    *,
    object_class: str | None = None,
    color: str | None = None,
) -> dict[str, object]:
    return {
        "intent": intent,
        "requested_action": action,
        "object": (
            {"class": object_class, "color": color}
            if object_class is not None
            else None
        ),
        "ambiguity": "none",
        "candidate_status": "proposed",
        "confidence": 0.95,
    }


class OfflineModelResponse:
    def __init__(self, payload: dict[str, object]) -> None:
        self.payload = payload

    def __enter__(self) -> "OfflineModelResponse":
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def read(self) -> bytes:
        body = {"choices": [{"message": {"content": json.dumps(self.payload)}}]}
        return json.dumps(body).encode("utf-8")


def duplicate_blue_balls() -> dict[str, object]:
    detections = []
    for ordinal, bearing in ((1, -12.0), (2, 16.0)):
        detections.append(
            {
                "object_id": f"discovery_ball_blue_{ordinal}",
                "label": f"Pelota azul {'izquierda' if ordinal == 1 else 'derecha'}",
                "object_class": "ball",
                "color": "blue",
                "confidence": 0.96,
                "distance_m": 0.9 + ordinal * 0.2,
                "bearing_deg": bearing,
                "approach_goal": {
                    "x_m": 0.6 + ordinal * 0.1,
                    "y_m": -0.2 if ordinal == 1 else 0.2,
                    "yaw_deg": bearing,
                },
            }
        )
    return inventory(detections)


def immediate_orbital_inventory() -> dict[str, object]:
    return inventory(
        [
            {
                "object_id": "discovery_ball_blue_1",
                "label": "Pelota azul",
                "object_class": "ball",
                "color": "blue",
                "confidence": 0.96,
                "distance_m": 1.1,
                "bearing_deg": -12.0,
                "approach_goal": {"x_m": 0.6, "y_m": -0.2, "yaw_deg": -12.0},
            },
            {
                # The safety contract intentionally permits only this stable demo ID.
                "object_id": "button_red",
                "label": "Boton rojo",
                "object_class": "button",
                "color": "red",
                "confidence": 0.96,
                "distance_m": 0.8,
                "bearing_deg": 18.0,
                "approach_goal": {"x_m": 0.5, "y_m": 0.3, "yaw_deg": 18.0},
            },
            {
                "object_id": "discovery_bottle_green_1",
                "label": "Botella verde",
                "object_class": "bottle",
                "color": "green",
                "confidence": 0.96,
                "distance_m": 1.3,
                "bearing_deg": 8.0,
                "approach_goal": {"x_m": 0.7, "y_m": 0.2, "yaw_deg": 8.0},
            },
        ]
    )


def inventory(detections: list[dict[str, object]]) -> dict[str, object]:
    for detection in detections:
        detection.setdefault("source", "semantic_discovery_ground_truth")
        detection.setdefault("localized", True)
        detection.setdefault("validated", True)
        detection.setdefault("motion_target_ready", True)
    return {
        "scenario": "lab_discovery",
        "mode": "orbital_simulated_inventory",
        "source": "semantic_discovery_ground_truth",
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "available": True,
        "scan_state": "orbital_ready",
        "camera": {
            "primary": "external_orbital",
            "robot_camera_role": "auxiliary",
            "base_rotation_required": False,
        },
        "detections": detections,
    }


def complete_terminal_action(
    simulation: ASGISyncClient,
    *,
    session_id: str,
    action: str,
    target: str,
    ordinal: int,
) -> dict[str, object]:
    """Publish the authoritative mock terminal event required before chaining."""

    simulation.app.state.runtime_action_store.update(
        {
            "schema": "tfg.hri.action_state.v1",
            "action_id": f"smoke-{action}-{ordinal}-completed",
            "command_id": f"smoke-{action}-{ordinal}-command",
            "action": action,
            "target": target,
            "phase": "completed",
            "message": f"Accion mock {action} completada.",
            "can_accept_normal_command": True,
            "source": "smoke_runtime_stub",
        }
    )
    runtime = simulation.get("/api/runtime/action-state")
    expect(runtime.status_code == 200, f"runtime terminal {action} fallo: {runtime.text}")
    runtime_state = runtime.json()["state"]
    expect(runtime_state["phase"] == "completed", f"{action} no publico terminal")
    expect(runtime_state["action"] == action, f"terminal de runtime cruzada: {runtime_state}")
    expect(runtime_state["target"] == target, f"terminal con objetivo cruzado: {runtime_state}")
    completed = simulation.get("/api/dialogue-state", params={"session_id": session_id})
    expect(completed.status_code == 200, f"estado terminal {action} fallo: {completed.text}")
    payload = completed.json()
    expect(payload["graph_node"] == "task_complete", f"{action} no finalizo el dialogo")
    expect(payload["active_task"] is None, f"{action} sigue activa tras terminal")
    terminal_task = payload["recent_tasks"][-1]
    expect(terminal_task["status"] == "completed", f"{action} no quedo completada")
    if action != "take_snapshot":
        expect(
            terminal_task["runtime_phase"] == "completed",
            f"{action} no recibio fase terminal",
        )
        expect(
            terminal_task["runtime_action"] == action,
            f"terminal de accion cruzada: {terminal_task}",
        )
    return payload


def build_client(root: Path, *, mode: str) -> ASGISyncClient:
    os.environ["TFG_TARGET_MODE"] = mode
    os.environ["TFG_GO2_REAL_MOTION_ENABLE"] = "0"
    settings = replace(
        get_settings(),
        transcriber_backend="mock",
        use_ros_orchestrator=False,
        semantic_interpreter_backend="local_model",
        semantic_interpreter_timeout_seconds=0.2,
        semantic_interpreter_local_endpoint=LOCAL_ENDPOINT,
        semantic_interpreter_local_model="offline-semantic-stub",
        semantic_interpreter_local_format="openai_chat",
        semantic_interpreter_local_first_before_cloud=True,
        semantic_interpreter_gemini_api_key="",
        semantic_interpreter_attach_dialogue=True,
        semantic_interpreter_recover_unknown_text=True,
        semantic_interpreter_recovery_min_confidence=0.80,
        simulation_auto_execute_dialogue=True,
        command_log_path=root / "commands.jsonl",
        activity_root=root / "activity",
        diagnostics_root=root / "diagnostics",
        activity_recent_limit=5,
    )
    return ASGISyncClient(create_app(settings))


model_candidates = [
    candidate("return_home", "return_home"),
    candidate("unknown", "none"),
    candidate("return_home", "return_home"),
]
model_requests: list[str] = []


def offline_urlopen(request: Any, timeout: float) -> OfflineModelResponse:
    expect(request.full_url == LOCAL_ENDPOINT, "el modelo intento usar un endpoint no local")
    expect(timeout == 0.2, "timeout semantico inesperado")
    expect(bool(model_candidates), "el gateway hizo mas consultas semanticas de las previstas")
    model_requests.append(request.full_url)
    return OfflineModelResponse(model_candidates.pop(0))


# Sustituye urllib antes de construir los gateways: ninguna consulta sale del proceso.
semantic_module.urllib.request.urlopen = offline_urlopen

with TemporaryDirectory(prefix="tfg-hri-fluent-") as raw_tmp:
    temp_root = Path(raw_tmp)
    simulation = build_client(temp_root / "simulation", mode="SIMULATION")
    session_id = "smoke-fluent-simulation"
    task_manager = simulation.app.state.task_manager

    # The external orbital camera publishes usable inventory before any request.
    simulation.app.state.perception_inventory_store.update(immediate_orbital_inventory())
    orbital = simulation.get("/api/perception/inventory")
    expect(orbital.status_code == 200, f"inventario orbital fallo: {orbital.text}")
    orbital_inventory = orbital.json()["inventory"]
    expect(orbital_inventory["available"] is True, "inventario orbital no disponible")
    expect(
        orbital_inventory["mode"] == "orbital_simulated_inventory",
        f"modo de inventario inesperado: {orbital_inventory}",
    )
    expect(
        {item["object_id"] for item in orbital_inventory["detections"]}
        == {"discovery_ball_blue_1", "button_red", "discovery_bottle_green_1"},
        f"inventario orbital inmediato incompleto: {orbital_inventory}",
    )
    expect(
        not task_manager.snapshot()["hardware"]["executions"],
        "el inventario orbital disparo movimiento antes de una orden",
    )
    print("[PASS] Inventario orbital inmediato sin giro 360 automatico.")

    expect(
        RuleIntentParser().parse(NATURAL_RECOVERY).action.value == "unknown",
        "la frase de recuperacion ya pertenece al parser cerrado",
    )
    recovered = simulation.post(
        "/api/dialogue-turn",
        json={
            "text": NATURAL_RECOVERY,
            "session_id": session_id,
            "source": "smoke_hri_fluent_simulation",
        },
    )
    expect(recovered.status_code == 200, f"recuperacion fallo: {recovered.text}")
    recovered_payload = recovered.json()
    semantic = recovered_payload["semantic_interpreter"]
    automatic = recovered_payload["auto_execution"]
    expect(
        semantic["provider"]["active_backend"] == "local_model",
        f"backend semantico inesperado: {semantic['provider']}",
    )
    expect(semantic["recovery"]["applied"] is True, "la frase natural no se recupero")
    expect(
        semantic["recovery"]["canonical_text"] == "robot, vuelve al origen",
        "la recuperacion no produjo el comando canonico esperado",
    )
    expect(semantic["execution_boundary"]["executed"] is False, "el modelo ejecuto")
    expect(automatic["enabled"] is True, "autoejecucion SIMULATION desactivada")
    expect(automatic["eligible"] is True, "accion recuperada no fue elegible")
    expect(automatic["dispatched"] is True, "accion recuperada no fue despachada")
    expect(
        automatic["execution"]["execution"]["outcome"]["executed"] is True,
        "TaskManager no ejecuto la accion recuperada",
    )
    expect(
        automatic["completion_requires_action_state"] is True,
        "el gateway anuncio finalizacion sin action_state",
    )
    complete_terminal_action(
        simulation,
        session_id=session_id,
        action="return_home",
        target="home",
        ordinal=1,
    )
    simulation.app.state.runtime_action_store.update(
        {
            "schema": "tfg.hri.action_state.v1",
            "action_id": "none",
            "action": "none",
            "target": "system",
            "phase": "idle",
            "message": "Runtime mock disponible para una nueva orden.",
            "can_accept_normal_command": True,
            "source": "smoke_runtime_stub",
        }
    )
    print("[PASS] Frase natural recuperada y accion segura autoejecutada sin boton.")

    simulation.app.state.perception_inventory_store.update(duplicate_blue_balls())
    clarification = simulation.post(
        "/api/dialogue-turn",
        json={
            "text": "robot, empuja la pelota azul",
            "session_id": session_id,
            "source": "smoke_hri_fluent_simulation",
        },
    )
    expect(clarification.status_code == 200, f"aclaracion fallo: {clarification.text}")
    clarification_payload = clarification.json()
    expect(
        clarification_payload["graph_node"] == "clarifying_object",
        "dos pelotas azules no solicitaron aclaracion",
    )
    expect(
        clarification_payload["auto_execution"]["dispatched"] is False,
        "la aclaracion despacho una accion",
    )
    expect(
        len(task_manager.snapshot()["hardware"]["executions"]) == 1,
        "la aclaracion alcanzo TaskManager",
    )
    print("[PASS] Aclaracion perceptiva sin despacho.")

    push = simulation.post(
        "/api/dialogue-turn",
        json={
            "text": "la segunda",
            "session_id": session_id,
            "source": "smoke_hri_fluent_simulation",
        },
    )
    expect(push.status_code == 200, f"push conversacional fallo: {push.text}")
    push_payload = push.json()
    automatic = push_payload["auto_execution"]
    expect(
        push_payload["object_id"] == "discovery_ball_blue_2",
        f"seleccion ordinal incorrecta: {push_payload}",
    )
    expect(automatic["enabled"] is True, "autoejecucion SIMULATION desactivada")
    expect(
        automatic["eligible"] is True,
        f"push seguro no fue elegible: {push_payload}",
    )
    expect(
        automatic["dispatched"] is True,
        f"push seguro no fue despachado: {automatic}",
    )
    expect(
        automatic["execution"]["execution"]["outcome"]["executed"] is True,
        "TaskManager no ejecuto el push",
    )
    expect(
        automatic["completion_requires_action_state"] is True,
        "el gateway anuncio finalizacion sin action_state",
    )
    runtime_snapshot = task_manager.snapshot()["hardware"]
    executions = runtime_snapshot["executions"]
    expect(len(executions) == 2, "el push no fue la unica ejecucion tras la aclaracion")
    expect(executions[-1]["action"] == "push_object", "se ejecuto otra accion")
    expect(
        executions[-1]["vision_state"]["last_inspection"]
        == "pushed_mock:discovery_ball_blue_2",
        "MockHardwareRuntime no registro el empuje de la pelota",
    )
    print("[PASS] Push seguro de pelota autoejecutado y registrado por el runtime mock.")

    complete_terminal_action(
        simulation,
        session_id=session_id,
        action="push_object",
        target="discovery_ball_blue_2",
        ordinal=2,
    )
    print("[PASS] Finalizacion autoritativa recibida por action_state.")

    # Restore the original orbital inventory and exercise each allowed interaction
    # only after the preceding authoritative terminal event has released the session.
    simulation.app.state.perception_inventory_store.update(immediate_orbital_inventory())
    chained_actions = (
        ("robot, pulsa el boton rojo", "press_button", "button_red", "pressed_mock:button_red"),
        (
            "robot, coge la botella verde",
            "grasp_object",
            "discovery_bottle_green_1",
            "grasped_mock:discovery_bottle_green_1",
        ),
        (
            "robot, saca una foto de la botella verde",
            "take_snapshot",
            "discovery_bottle_green_1",
            None,
        ),
    )
    for ordinal, (text, action, target, inspection) in enumerate(chained_actions, start=3):
        chained = simulation.post(
            "/api/dialogue-turn",
            json={
                "text": text,
                "session_id": session_id,
                "source": "smoke_hri_fluent_simulation",
            },
        )
        expect(chained.status_code == 200, f"{action} encadenada fallo: {chained.text}")
        chained_payload = chained.json()
        chained_auto = chained_payload["auto_execution"]
        expect(chained_payload["command"]["action"] == action, f"accion incorrecta: {chained_payload}")
        expect(chained_auto["eligible"] is True, f"{action} no fue elegible")
        expect(chained_auto["dispatched"] is True, f"{action} no fue despachada")
        expect(
            chained_auto["execution"]["execution"]["outcome"]["executed"] is True,
            f"TaskManager no ejecuto {action}",
        )
        latest_execution = task_manager.snapshot()["hardware"]["executions"][-1]
        expect(latest_execution["action"] == action, f"runtime ejecuto otra accion: {latest_execution}")
        if inspection is not None:
            expect(
                latest_execution["vision_state"]["last_inspection"] == inspection,
                f"runtime mock no registro {action}",
            )
        else:
            expect(
                latest_execution["vision_state"]["front_snapshots"] >= 1,
                "runtime mock no registro la foto dirigida con la camara frontal",
            )
        complete_terminal_action(
            simulation,
            session_id=session_id,
            action=action,
            target=target,
            ordinal=ordinal,
        )

    executed_actions = [
        execution["action"] for execution in task_manager.snapshot()["hardware"]["executions"]
    ]
    expect(
        not {"scan_environment", "turn_left", "turn_right"} & set(executed_actions),
        f"el inventario orbital programo una rotacion o barrido automatico: {executed_actions}",
    )
    expect(
        executed_actions[-4:] == ["push_object", "press_button", "grasp_object", "take_snapshot"],
        f"cadena de interacciones inesperada: {executed_actions}",
    )
    print("[PASS] Push, pulsacion, agarre y foto encadenados con estados terminales.")

    second = simulation.post(
        "/api/dialogue-turn",
        json={
            "text": "robot, estado",
            "session_id": session_id,
            "source": "smoke_hri_fluent_simulation",
        },
    )
    expect(second.status_code == 200, f"segunda orden rechazada: {second.text}")
    second_payload = second.json()
    expect(
        second_payload["command"]["action"] == "report_status",
        "la segunda orden cambio de accion",
    )
    expect(
        second_payload["auto_execution"]["dispatched"] is True,
        "la segunda orden no fue aceptada tras completar",
    )
    expect(
        len(task_manager.snapshot()["hardware"]["executions"]) == 6,
        "la segunda orden no alcanzo el runtime mock",
    )
    print("[PASS] Segunda orden aceptada despues de completar.")

    hardware = build_client(temp_root / "hardware", mode="HARDWARE")
    hardware_turn = hardware.post(
        "/api/dialogue-turn",
        json={
            "text": NATURAL_RECOVERY,
            "session_id": "smoke-fluent-hardware",
            "source": "smoke_hri_fluent_simulation",
        },
    )
    expect(hardware_turn.status_code == 200, f"turno HARDWARE fallo: {hardware_turn.text}")
    hardware_auto = hardware_turn.json()["auto_execution"]
    expect(hardware_auto["mode"] == "HARDWARE", "perfil HARDWARE no activo")
    expect(hardware_auto["enabled"] is False, "HARDWARE heredo autoejecucion")
    expect(hardware_auto["eligible"] is False, "HARDWARE marco orden autoelegible")
    expect(hardware_auto["dispatched"] is False, "HARDWARE despacho sin operador")
    expect(
        hardware_auto["hardware_confirmation_unchanged"] is True,
        "la politica altero la confirmacion de hardware",
    )
    expect(hardware.app.state.task_manager.last_outcome is None, "HARDWARE alcanzo runtime")
    print("[PASS] HARDWARE no hereda autoejecucion ni alcanza el runtime.")

expect(not model_candidates, "no se ejercitaron todas las respuestas semanticas offline")
expect(len(model_requests) == 3, "numero inesperado de consultas al stub semantico")
print("[PASS] Smoke HRI fluido SIMULATION completo, determinista y offline.")
PY
