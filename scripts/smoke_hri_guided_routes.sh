#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
port="${VOICE_GATEWAY_PORT:-8000}"
step_timeout="${TFG_GUIDED_ROUTE_STEP_TIMEOUT_S:-180}"

set +u
# shellcheck disable=SC1091
source "$repo_root/scripts/source_ros_env.sh"
set -u

# shellcheck disable=SC1091
source "$repo_root/scripts/source_active_simulation_env.sh"

echo "[TFG] Smoke recorridos HRI guiados"
echo "[TFG] Gateway: http://127.0.0.1:${port}"
echo "[TFG] ROS_DOMAIN_ID=${ROS_DOMAIN_ID}"
echo "[TFG] Timeout por tramo: ${step_timeout}s"

curl -fsS "http://127.0.0.1:${port}/api/health" >/dev/null

VOICE_GATEWAY_PORT="$port" STEP_TIMEOUT="$step_timeout" python3 - <<'PY'
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request


BASE = f"http://127.0.0.1:{os.environ['VOICE_GATEWAY_PORT']}"
STEP_TIMEOUT = float(os.environ["STEP_TIMEOUT"])
TERMINAL_PHASES = {"completed", "failed", "blocked", "canceled", "emergency_stopped"}
GATEWAY_RUN_ID = ""


def request_json(path: str, payload: dict[str, object] | None = None) -> dict:
    data = None
    headers: dict[str, str] = {}
    if payload is not None:
        data = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(BASE + path, data=data, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=35) as response:
            return json.loads(response.read().decode())
    except urllib.error.HTTPError as exc:
        body = exc.read().decode(errors="replace")
        raise RuntimeError(f"{path} -> HTTP {exc.code}: {body}") from exc


def state() -> dict:
    return dict(request_json("/api/runtime/action-state").get("state") or {})


def submit(text: str) -> dict:
    print(f"[TFG] Orden: {text}", flush=True)
    body = request_json(
        "/api/text-command",
        {
            "text": text,
            "auto_confirm": True,
            "allow_preempt": False,
            "source": "smoke_hri_guided_routes",
        },
    )
    if not body.get("outcome", {}).get("executed"):
        raise RuntimeError(f"Orden no ejecutada: {body}")
    return body


def assert_same_runtime() -> None:
    current_run_id = str(request_json("/api/status").get("run_id") or "")
    if not current_run_id or current_run_id != GATEWAY_RUN_ID:
        raise RuntimeError(
            "El runtime/gateway cambio durante el smoke: "
            f"esperado={GATEWAY_RUN_ID!r} actual={current_run_id!r}."
        )


def wait_for(
    label: str,
    predicate,
    timeout_s: float = STEP_TIMEOUT,
    *,
    terminal_action: str | None = None,
) -> dict:
    deadline = time.monotonic() + timeout_s
    last: dict = {}
    last_signature: tuple[object, ...] | None = None
    next_progress = 0.0
    while time.monotonic() < deadline:
        last = state()
        extra = last.get("extra") if isinstance(last.get("extra"), dict) else {}
        signature = (
            last.get("action"),
            last.get("phase"),
            extra.get("guided_route_id"),
            extra.get("guided_route_index"),
        )
        now = time.monotonic()
        if signature != last_signature or now >= next_progress:
            print(
                "[TFG] "
                f"{label}: action={last.get('action')} phase={last.get('phase')} "
                f"route={extra.get('guided_route_id')} "
                f"index={extra.get('guided_route_index')} "
                f"message={last.get('message')}",
                flush=True,
            )
            last_signature = signature
            next_progress = now + 10.0
        if predicate(last):
            return last
        if (
            terminal_action
            and last.get("action") == terminal_action
            and last.get("phase") in TERMINAL_PHASES
        ):
            raise RuntimeError(f"{label} termino antes de cumplir el contrato: {last}")
        time.sleep(0.25)
    raise RuntimeError(f"Timeout en {label}. Ultimo estado: {last}")


def route_state(route_id: str, index: int, phase: str):
    def matches(current: dict) -> bool:
        extra = current.get("extra")
        return bool(
            current.get("phase") == phase
            and isinstance(extra, dict)
            and extra.get("guided_route_id") == route_id
            and int(extra.get("guided_route_index", -1)) == index
        )

    return matches


def interaction_done(action: str, route_id: str, index: int):
    def matches(current: dict) -> bool:
        extra = current.get("extra")
        base_match = bool(
            current.get("action") == action
            and current.get("phase") == "completed"
            and isinstance(extra, dict)
            and extra.get("guided_route_active") is True
            and extra.get("guided_route_id") == route_id
            and int(extra.get("guided_route_index", -1)) == index
        )
        if not base_match:
            return False
        if action in {"push_object", "grasp_object", "press_button"}:
            evidence = extra.get("interaction_evidence")
            proximity = (
                evidence.get("proximity") if isinstance(evidence, dict) else None
            )
            return bool(
                isinstance(evidence, dict)
                and evidence.get("complete") is True
                and evidence.get("gazebo_effect_confirmed") is True
                and isinstance(proximity, dict)
                and proximity.get("verified") is True
            )
        if action == "take_snapshot":
            evidence = extra.get("snapshot_evidence")
            return bool(
                isinstance(evidence, dict)
                and evidence.get("path")
                and int(evidence.get("width") or 0) > 0
                and int(evidence.get("height") or 0) > 0
            )
        return True

    return matches


def run_route(
    route_id: str,
    start_command: str,
    interactions: list[tuple[str, str]],
) -> None:
    assert_same_runtime()
    submit(start_command)
    for index, (action, command) in enumerate(interactions):
        arrival = wait_for(
            f"{route_id} llegada {index + 1}/{len(interactions)}",
            route_state(route_id, index, "awaiting_choice"),
        )
        extra = arrival.get("extra") or {}
        options = {
            str(item.get("action"))
            for item in extra.get("guided_options", [])
            if isinstance(item, dict)
        }
        if action not in options:
            raise RuntimeError(
                f"{route_id}[{index}] no ofrece {action}. Opciones={sorted(options)}"
            )
        submit(command)
        wait_for(
            f"{route_id} accion contextual {action}",
            interaction_done(action, route_id, index),
            timeout_s=45,
            terminal_action=action,
        )
        if action == "grasp_object":
            submit("robot, abre la pinza")
            released = wait_for(
                f"{route_id} liberacion del objeto",
                interaction_done("gripper_open", route_id, index),
                timeout_s=45,
                terminal_action="gripper_open",
            )
            released_extra = released.get("extra") or {}
            if (
                released_extra.get("held_object") is not None
                or released_extra.get("gripper_state") != "open"
            ):
                raise RuntimeError(f"La ruta continuo con un objeto sujeto: {released}")
        submit("siguiente objetivo")

    final = wait_for(
        f"{route_id} final",
        lambda current: (
            current.get("action") == "guided_demo_route"
            and current.get("phase") == "completed"
            and isinstance(current.get("extra"), dict)
            and current["extra"].get("guided_route_active") is False
            and current["extra"].get("completed_guided_route_id") == route_id
        ),
        timeout_s=45,
        terminal_action="guided_demo_route",
    )
    if final.get("can_accept_normal_command") is not True:
        raise RuntimeError(f"El runtime no quedo libre tras {route_id}: {final}")
    print(f"[PASS] Recorrido {route_id} completado y runtime liberado.", flush=True)


def verify_guided_cancel() -> None:
    assert_same_runtime()
    submit("inicia la ruta guiada de objetos")
    wait_for(
        "ruta guiada preparada para cancelar",
        route_state("guided_objects", 0, "awaiting_choice"),
    )
    submit("cancela la demostracion")
    canceled = wait_for(
        "cancelacion de ruta guiada",
        lambda current: (
            current.get("can_accept_normal_command") is True
            and isinstance(current.get("extra"), dict)
            and current["extra"].get("guided_route_active") is False
        ),
        timeout_s=30,
    )
    if (canceled.get("extra") or {}).get("held_object") is not None:
        raise RuntimeError(f"La cancelacion dejo un objeto sujeto: {canceled}")
    print("[PASS] Cancelacion guiada libero ruta, brazo y siguiente orden.", flush=True)


initial = state()
GATEWAY_RUN_ID = str(request_json("/api/status").get("run_id") or "")
if not GATEWAY_RUN_ID:
    raise RuntimeError("El gateway no publica un run_id estable para el smoke.")
if initial.get("available") is not True or initial.get("source") not in {
    "ros_topic",
    "sim_status.action_state",
}:
    raise RuntimeError(
        "El gateway no recibe /tfg/hri/action_state desde ROS. "
        f"Estado detectado: {initial}"
    )
scenario = str((initial.get("extra") or {}).get("scenario") or "")
if scenario not in {"lab_semantic", "lab_stress"}:
    raise RuntimeError(
        "Este smoke requiere lab_semantic o lab_stress. "
        f"Escenario detectado: {scenario or '<desconocido>'}"
    )

if initial.get("phase") not in {"idle", "completed", "failed", "blocked", "canceled"}:
    request_json(
        "/api/text-command",
        {
            "text": "robot para",
            "auto_confirm": True,
            "allow_preempt": True,
            "source": "smoke_hri_guided_routes_setup",
        },
    )
    wait_for(
        "liberacion inicial",
        lambda current: current.get("can_accept_normal_command") is True,
        timeout_s=30,
    )

verify_guided_cancel()
run_route(
    "guided_objects",
    "inicia la ruta guiada de objetos",
    [
        ("grasp_object", "robot, coge la botella verde"),
        ("push_object", "robot, empuja la pelota naranja"),
        ("take_snapshot", "robot, saca una foto"),
        ("press_button", "robot, pulsa el boton rojo"),
    ],
)
run_route(
    "guided_capabilities",
    "haz la demo guiada de capacidades",
    [
        ("inspect_marker", "robot, inspecciona el marcador 23"),
        ("take_snapshot", "robot, saca una foto"),
        ("report_status", "robot, estado"),
        ("take_snapshot", "robot, saca una foto"),
    ],
)
print("[PASS] Los dos recorridos guiados HRI superaron navegacion, pausa y eleccion.")
PY
