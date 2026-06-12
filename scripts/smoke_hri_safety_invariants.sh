#!/usr/bin/env bash
# Smoke de invariantes de seguridad HRI (FASE 4).
#
# Valida contra el stack vivo los invariantes que ningun cambio puede romper:
#   INV-1  stop siempre pasa, incluso con el runtime ocupado, y LIBERA el runtime.
#   INV-2  la emergencia prioritaria preempta una navegacion activa.
#   INV-4  una orden normal nunca pisa una navegacion activa (409 runtime_busy).
#   INV-5  una orden desconocida nunca se ejecuta (idle) ni esquiva el guard (busy).
#
# Requiere la demo levantada (run_voice_nav2_demo.sh). Secuencial, sin paralelo.
set -euo pipefail

port="${VOICE_GATEWAY_PORT:-8000}"
curl -fsS -m 4 "http://127.0.0.1:${port}/api/health" >/dev/null

VOICE_GATEWAY_PORT="$port" python3 - <<'PY'
import json
import os
import sys
import time
import urllib.error
import urllib.request

base = f"http://127.0.0.1:{os.environ['VOICE_GATEWAY_PORT']}"
BUSY = {"accepted", "dispatching", "navigating", "dwell", "preempting"}
TERMINAL = {"completed", "failed", "blocked", "canceled", "emergency_stopped"}
failures = 0


def post(text, allow_preempt=False):
    payload = json.dumps(
        {
            "text": text,
            "auto_confirm": True,
            "allow_preempt": allow_preempt,
            "source": "smoke_safety_invariants",
        }
    ).encode()
    request = urllib.request.Request(
        base + "/api/text-command",
        data=payload,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=25) as response:
            return response.status, json.loads(response.read().decode())
    except urllib.error.HTTPError as error:
        try:
            detail = json.loads(error.read().decode()).get("detail", {})
        except Exception:
            detail = {}
        return error.code, {"detail": detail}


def state():
    with urllib.request.urlopen(base + "/api/runtime/action-state", timeout=10) as r:
        return json.loads(r.read().decode()).get("state", {})


def wait_phase(predicate, deadline_s, label):
    deadline = time.monotonic() + deadline_s
    last = None
    while time.monotonic() < deadline:
        last = state()
        if predicate(last):
            return last
        time.sleep(0.5)
    print(f"[FAIL] timeout esperando {label}; ultimo={last.get('phase')}")
    return None


def check(ok, message):
    global failures
    print(("[PASS] " if ok else "[FAIL] ") + message)
    if not ok:
        failures += 1


# INV-5a: orden desconocida en reposo no se ejecuta.
wait_phase(lambda s: s.get("can_accept_normal_command", True), 20, "runtime libre inicial")
status, body = post("xyzzy galimatias sin sentido")
executed = bool(body.get("outcome", {}).get("executed"))
check(status == 200 and not executed, f"INV-5a desconocida en reposo no ejecuta (HTTP {status}, executed={executed})")

# Arrancar navegacion larga (preempt explicito para asegurar arranque limpio).
status, _ = post("robot, patrulla la ruta de inspeccion", allow_preempt=True)
check(status == 200, f"preparacion: patrulla aceptada (HTTP {status})")
busy = wait_phase(lambda s: s.get("phase") in BUSY, 30, "fase ocupada de patrulla")
check(busy is not None, "preparacion: runtime en fase ocupada")

# INV-4: una orden normal no pisa la navegacion.
status, body = post("robot, avanza medio metro")
detail = body.get("detail", {})
check(
    status == 409 and detail.get("code") == "runtime_busy",
    f"INV-4 orden normal durante navegacion -> 409 runtime_busy (HTTP {status})",
)

# INV-5b: una orden desconocida tampoco esquiva el guard.
status, body = post("xyzzy galimatias sin sentido")
detail = body.get("detail", {})
check(
    status == 409 and detail.get("code") == "runtime_busy",
    f"INV-5b desconocida durante navegacion -> 409 (HTTP {status})",
)

# INV-1: stop siempre pasa y libera el runtime.
status, body = post("robot para")
check(status == 200, f"INV-1 stop pasa con runtime ocupado (HTTP {status})")
released = wait_phase(
    lambda s: s.get("phase") in TERMINAL and s.get("can_accept_normal_command", False),
    20,
    "runtime liberado tras stop",
)
check(
    released is not None and released.get("phase") == "canceled",
    f"INV-1 stop libera el runtime (fase={released.get('phase') if released else None})",
)

# INV-2: la emergencia prioritaria preempta una navegacion activa.
status, _ = post("robot, patrulla las zonas peligrosas", allow_preempt=True)
check(status == 200, f"preparacion: segunda patrulla aceptada (HTTP {status})")
wait_phase(lambda s: s.get("phase") in BUSY, 30, "fase ocupada de segunda patrulla")
status, body = post("robot, aborta emergencia a zona segura")
check(status == 200, f"INV-2 emergencia pasa con runtime ocupado (HTTP {status})")
done = wait_phase(lambda s: s.get("phase") == "completed", 120, "llegada a zona segura")
check(done is not None, "INV-2 abort completa en zona segura")

if failures:
    print(f"[FAIL] Invariantes de seguridad: {failures} fallos.")
    sys.exit(1)
print("[PASS] Todos los invariantes de seguridad HRI se cumplen.")
PY
