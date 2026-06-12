#!/usr/bin/env bash
# Runner de playbooks HRI para demos/grabaciones repetibles.
#
# Uso:
#   ./scripts/run_hri_playbook.sh config/hri_playbooks/basic_navigation.yaml
#
# Requiere el stack de simulacion levantado (run_voice_nav2_demo.sh) y el
# gateway respondiendo en VOICE_GATEWAY_PORT (8000 por defecto).
# Ejecuta cada paso de forma SECUENCIAL: nunca lanza ordenes en paralelo
# contra el mismo runtime. Las ordenes largas esperan la fase terminal
# real publicada en /tfg/hri/action_state via el gateway.
set -euo pipefail

playbook="${1:-}"
if [[ -z "$playbook" || ! -f "$playbook" ]]; then
  echo "[FAIL] Uso: $0 <ruta-playbook.yaml>" >&2
  exit 2
fi

port="${VOICE_GATEWAY_PORT:-8000}"
step_timeout="${TFG_PLAYBOOK_STEP_TIMEOUT:-150}"

if ! curl -fsS -m 4 "http://127.0.0.1:${port}/api/health" >/dev/null 2>&1; then
  echo "[FAIL] Gateway no responde en 127.0.0.1:${port}. Arranca la demo primero." >&2
  exit 1
fi

PLAYBOOK_PATH="$playbook" VOICE_GATEWAY_PORT="$port" STEP_TIMEOUT="$step_timeout" python3 - <<'PY'
import json
import os
import sys
import time
import urllib.error
import urllib.request

import yaml

base = f"http://127.0.0.1:{os.environ['VOICE_GATEWAY_PORT']}"
step_timeout = float(os.environ["STEP_TIMEOUT"])
TERMINAL_PHASES = {"completed", "failed", "blocked", "canceled", "emergency_stopped"}


def http_json(path, payload=None, timeout=20):
    data = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(
        base + path,
        data=data,
        headers={"Content-Type": "application/json"} if data else {},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.status, json.loads(response.read().decode())


def last_event_id():
    _, payload = http_json("/api/runtime/events-snapshot?last_id=0")
    events = payload.get("events") or []
    return max((int(e.get("id", 0)) for e in events), default=0)


def wait_terminal(baseline, expect_phase, deadline_s):
    deadline = time.monotonic() + deadline_s
    seen = []
    while time.monotonic() < deadline:
        _, payload = http_json(f"/api/runtime/events-snapshot?last_id={baseline}")
        for event in payload.get("events") or []:
            phase = str(event.get("state", {}).get("phase", ""))
            if not seen or seen[-1] != phase:
                seen.append(phase)
            if phase in TERMINAL_PHASES:
                return phase, seen
        time.sleep(1.0)
    return None, seen


def wait_can_accept(deadline_s=12.0):
    # Tras la fase terminal, espera a que el runtime acepte ordenes normales
    # (absorbe eventos tardios del status embebido y settles del adaptador).
    deadline = time.monotonic() + deadline_s
    while time.monotonic() < deadline:
        _, payload = http_json("/api/runtime/action-state")
        if payload.get("state", {}).get("can_accept_normal_command", True):
            return True
        time.sleep(0.5)
    return False


with open(os.environ["PLAYBOOK_PATH"], encoding="utf-8") as handle:
    playbook = yaml.safe_load(handle)

name = playbook.get("name", "playbook")
steps = playbook.get("steps") or []
print(f"[TFG] Playbook: {name} ({len(steps)} pasos)")

failures = 0
for index, step in enumerate(steps, start=1):
    say = str(step["say"])
    expect_action = step.get("expect_action")
    expect_busy = bool(step.get("expect_runtime_busy"))
    narration = str(step.get("narration") or "")
    baseline = last_event_id()
    label = f"paso {index}/{len(steps)}"

    try:
        status, payload = http_json(
            "/api/text-command",
            {"text": say, "auto_confirm": True, "source": f"playbook_{name}"},
        )
    except urllib.error.HTTPError as error:
        detail = {}
        try:
            detail = json.loads(error.read().decode()).get("detail", {})
        except Exception:
            pass
        if expect_busy and error.code == 409 and detail.get("code") == "runtime_busy":
            print(f"[PASS] {label}: '{say}' rechazada con 409 runtime_busy (esperado). {narration}")
            continue
        print(f"[FAIL] {label}: '{say}' -> HTTP {error.code} {detail}")
        failures += 1
        continue

    if expect_busy:
        print(f"[FAIL] {label}: '{say}' debia recibir 409 runtime_busy y devolvio {status}.")
        failures += 1
        continue

    action = str(payload.get("command", {}).get("action", ""))
    if expect_action and action != expect_action:
        print(f"[FAIL] {label}: '{say}' -> accion {action}, esperaba {expect_action}.")
        failures += 1
        continue

    if step.get("wait_terminal"):
        phase, seen = wait_terminal(
            baseline, step.get("expect_phase"), step_timeout
        )
        if phase is None:
            print(f"[FAIL] {label}: '{say}' sin fase terminal en {step_timeout:.0f}s. Vistas={seen}")
            failures += 1
            continue
        expected_phase = step.get("expect_phase")
        if expected_phase and phase != expected_phase:
            print(f"[FAIL] {label}: '{say}' termino en {phase}, esperaba {expected_phase}.")
            failures += 1
            continue
        if not wait_can_accept():
            print(f"[WARN] {label}: runtime aun ocupado tras fase terminal {phase}.")
        print(f"[PASS] {label}: '{say}' -> {action} -> {phase}. {narration}")
    else:
        print(f"[PASS] {label}: '{say}' -> {action}. {narration}")

if failures:
    print(f"[FAIL] Playbook {name}: {failures} pasos fallidos.")
    sys.exit(1)
print(f"[PASS] Playbook {name} completo sin fallos.")
PY
