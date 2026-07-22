#!/usr/bin/env bash
set -euo pipefail

# Live verification for an already-running lab_stress simulation.  It never
# starts or stops Gazebo, ROS, Nav2, or any hardware process.

repo_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
runtime_env="${TFG_ACTIVE_SIMULATION_ENV:-$repo_root/var/voice_nav2_demo/latest/runtime.env}"
port="${VOICE_GATEWAY_PORT:-8000}"
total_timeout_s="${TFG_STRESS_RECOVERY_TOTAL_TIMEOUT_S:-120}"
failure_timeout_s="${TFG_STRESS_RECOVERY_FAILURE_TIMEOUT_S:-75}"
recovery_timeout_s="${TFG_STRESS_RECOVERY_SAFE_COMMAND_TIMEOUT_S:-35}"

fail() {
  printf '[FAIL] %s\n' "$*" >&2
  exit 1
}

for setting in total_timeout_s failure_timeout_s recovery_timeout_s; do
  value="${!setting}"
  [[ "$value" =~ ^[1-9][0-9]*$ ]] || \
    fail "$setting debe ser un entero positivo; recibido=$value."
done

(( failure_timeout_s + recovery_timeout_s < total_timeout_s )) || \
  fail 'El presupuesto total debe dejar margen despues de fallo y recuperacion.'
[[ -f "$runtime_env" ]] || \
  fail "No existe el entorno de la simulacion activa: $runtime_env"

set +u
# shellcheck disable=SC1091
source "$repo_root/scripts/source_ros_env.sh"
export TFG_ACTIVE_SIMULATION_ENV="$runtime_env"
# shellcheck disable=SC1091
source "$repo_root/scripts/source_active_simulation_env.sh"
set -u

[[ "${ROS_DOMAIN_ID:-}" == "42" ]] || \
  fail "ROS_DOMAIN_ID debe ser 42; se recibio ${ROS_DOMAIN_ID:-<vacio>}."
[[ "${ROS_LOCALHOST_ONLY:-}" == "1" ]] || \
  fail 'ROS_LOCALHOST_ONLY debe permanecer en 1.'
[[ "${CYCLONEDDS_URI:-}" == file://* ]] || \
  fail 'CYCLONEDDS_URI debe proceder del runtime local de la simulacion.'
[[ -f "${CYCLONEDDS_URI#file://}" ]] || \
  fail 'El perfil CycloneDDS publicado por el runtime no existe.'
[[ "${CYCLONEDDS_URI##*/}" == "cyclonedds-local.xml" ]] || \
  fail 'CYCLONEDDS_URI debe apuntar al cyclonedds-local.xml del runtime.'

for real_flag in \
  TFG_GO2_REAL_MOTION_ENABLE \
  TFG_GO2_REAL_NAV_ENABLE \
  TFG_GO2_REAL_ARM_ENABLE \
  TFG_GO2_REAL_FULL_ENABLE; do
  [[ "${!real_flag:-0}" != "1" ]] || \
    fail "$real_flag=1 no esta permitido por este smoke solo SIMULATION."
done

printf '[TFG] Smoke vivo de recuperacion lab_stress sobre simulacion ya arrancada\n'
printf '[TFG] Gateway: http://127.0.0.1:%s | presupuesto total=%ss\n' "$port" "$total_timeout_s"

if ! VOICE_GATEWAY_PORT="$port" \
  FAILURE_TIMEOUT_SECONDS="$failure_timeout_s" \
  RECOVERY_TIMEOUT_SECONDS="$recovery_timeout_s" \
  timeout --foreground --kill-after=8s "$total_timeout_s" python3 - <<'PY'
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from typing import Any


BASE = f"http://127.0.0.1:{os.environ['VOICE_GATEWAY_PORT']}"
FAILURE_TIMEOUT = float(os.environ["FAILURE_TIMEOUT_SECONDS"])
RECOVERY_TIMEOUT = float(os.environ["RECOVERY_TIMEOUT_SECONDS"])
TERMINAL = {"completed", "failed", "blocked", "canceled", "emergency_stopped"}
EXPECTED_SCENARIO = "lab_stress"


def fail(message: str, payload: object | None = None) -> None:
    detail = "" if payload is None else "\n" + json.dumps(
        payload, ensure_ascii=False, indent=2, sort_keys=True
    )
    raise SystemExit(f"[FAIL] {message}{detail}")


def request_json(
    path: str,
    *,
    payload: dict[str, object] | None = None,
    timeout: float = 10.0,
) -> dict[str, Any]:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        BASE + path,
        data=data,
        method="GET" if payload is None else "POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        fail(f"HTTP {exc.code} en {path}: {detail}")
    except (OSError, ValueError, urllib.error.URLError) as exc:
        fail(f"HTTP {path} no disponible: {exc}")
    if not isinstance(body, dict):
        fail(f"Respuesta no estructurada en {path}", body)
    return body


def action_state() -> dict[str, Any]:
    state = request_json("/api/runtime/action-state").get("state")
    if not isinstance(state, dict):
        fail("El gateway no publico action_state.")
    return state


def submit(text: str, *, allow_preempt: bool = False) -> tuple[dict[str, Any], str]:
    before = action_state()
    if before.get("can_accept_normal_command") is not True:
        fail("El smoke no preempta una accion activa.", before)
    result = request_json(
        "/api/text-command",
        payload={
            "text": text,
            "auto_confirm": True,
            "allow_preempt": allow_preempt,
            "source": "smoke_simulation_stress_recovery_live",
        },
        timeout=25.0,
    )
    command = result.get("command") or {}
    outcome = result.get("outcome") or {}
    if not isinstance(command, dict) or not isinstance(outcome, dict):
        fail("La respuesta de text-command no respeta el contrato.", result)
    if outcome.get("executed") is not True:
        fail(f"La orden {text!r} no fue despachada.", result)
    action = str(command.get("action") or "")
    if not action:
        fail("La orden ejecutada no publico action canonica.", result)
    return before, action


def wait_for_terminal(
    *,
    expected_action: str,
    previous_action_id: str,
    timeout_seconds: float,
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_seconds
    seen_new_action = False
    seen_phases: list[str] = []
    last_state: dict[str, Any] = {}
    while time.monotonic() < deadline:
        state = action_state()
        action_id = str(state.get("action_id") or "")
        action = str(state.get("action") or "")
        phase = str(state.get("phase") or "idle")
        if action_id and action_id != previous_action_id:
            seen_new_action = True
        if seen_new_action and action == expected_action:
            if not seen_phases or seen_phases[-1] != phase:
                print(f"[TFG] accion={action} fase={phase}", flush=True)
                seen_phases.append(phase)
            if phase in TERMINAL:
                return state
        last_state = state
        time.sleep(0.2)
    fail(
        f"Timeout de {timeout_seconds:.0f}s esperando terminal de {expected_action}; "
        f"nuevo_action={seen_new_action} fases={seen_phases}",
        last_state,
    )


def main() -> None:
    health = request_json("/api/health")
    if health.get("status") != "ok" or health.get("target_mode") != "SIMULATION":
        fail("El gateway activo no es una simulacion saludable.", health)
    contract = request_json("/api/runtime-contract")
    if (
        contract.get("target_mode") != "SIMULATION"
        or contract.get("deployment_profile") != "SIMULATION"
        or contract.get("real_motion_enabled") is not False
    ):
        fail("El contrato activo no permite el smoke solo SIMULATION.", contract)
    inventory = request_json("/api/perception/inventory").get("inventory")
    if not isinstance(inventory, dict) or inventory.get("scenario") != EXPECTED_SCENARIO:
        fail(
            f"El runtime activo debe ser {EXPECTED_SCENARIO}.",
            inventory if isinstance(inventory, dict) else {"inventory": inventory},
        )

    before, blocked_action = submit("robot, navega a x 2.55 y 2.65")
    blocked_terminal = wait_for_terminal(
        expected_action=blocked_action,
        previous_action_id=str(before.get("action_id") or ""),
        timeout_seconds=FAILURE_TIMEOUT,
    )
    blocked_phase = str(blocked_terminal.get("phase") or "")
    if blocked_phase not in {"failed", "blocked"}:
        fail(
            "La meta deliberadamente inaccesible no termino failed/blocked.",
            blocked_terminal,
        )
    if blocked_terminal.get("can_accept_normal_command") is not True:
        fail("El fallo terminal no libero la cola HRI.", blocked_terminal)
    print("[PASS] Meta inaccesible termino y libero la cola HRI.", flush=True)

    before, safe_action = submit("robot, vuelve a casa")
    safe_terminal = wait_for_terminal(
        expected_action=safe_action,
        previous_action_id=str(before.get("action_id") or ""),
        timeout_seconds=RECOVERY_TIMEOUT,
    )
    if safe_terminal.get("phase") != "completed":
        fail("La orden segura posterior no completo.", safe_terminal)
    if safe_terminal.get("can_accept_normal_command") is not True:
        fail("La orden segura completo sin liberar una nueva orden.", safe_terminal)
    print("[PASS] Orden segura posterior aceptada y completada.", flush=True)


if __name__ == "__main__":
    main()
PY
then
  fail "El smoke de recuperacion lab_stress fallo o alcanzo el presupuesto total de ${total_timeout_s}s."
fi

printf '[PASS] Smoke vivo de recuperacion lab_stress completo.\n'
