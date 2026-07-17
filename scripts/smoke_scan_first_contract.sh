#!/usr/bin/env bash
# Smoke offline del contrato inventory-readiness (perception_bridge/scan_gate.py).
#
# No necesita ROS, Gazebo ni Ultralytics: valida que, hasta disponer de un
# inventario util, solo se permiten parada/emergencia/estado/observacion y la
# actualizacion o recuperacion de cobertura; las acciones dirigidas a objetos
# quedan bloqueadas. La ruta normal puede quedar lista con inventario orbital,
# sin giro de base.
#
# Complementa (no sustituye) la validacion HRI viva en Ubuntu.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
bridge_src="$repo_root/ros2_ws/src/bridges/perception_bridge"

echo "[TFG] Smoke contrato inventory-readiness (offline)"

PYTHONPATH="$bridge_src${PYTHONPATH:+:$PYTHONPATH}" python3 - <<'PY'
from perception_bridge.scan_gate import (
    ScanGateInputs,
    ScanPhase,
    evaluate_scan_phase,
    gate_action,
    is_scan_ready,
)

failures = []


def check(name, condition):
    status = "PASS" if condition else "FAIL"
    print(f"  [{status}] {name}")
    if not condition:
        failures.append(name)


needs_scan = ScanGateInputs()
ready = ScanGateInputs(inventory_available=True, detection_count=3, localized_count=3,
                       inventory_age_s=2.0)

# 1. Sin inventario: seguridad/observacion/recuperacion SIEMPRE pasan.
check("estado disponible sin inventario", gate_action("report_status", needs_scan).allowed)
check("parada disponible sin inventario", gate_action("stop", needs_scan).allowed)
check("abort a zona segura sin inventario",
      gate_action("emergency_abort_to_safe_zone", needs_scan).allowed)
check("recuperacion de cobertura disponible sin inventario",
      gate_action("explore_environment", needs_scan).allowed)
check("foto/observacion disponible sin inventario",
      gate_action("take_snapshot", needs_scan).allowed)

# 2. Sin inventario: acciones sobre objetos/entorno BLOQUEADAS. Incluye la pinza
#    (manipulacion fisica) y return_home (navegacion): no son observacion.
for action in ("find_visual_target", "approach_marker", "push_object",
               "grasp_object", "press_button", "go_to_pose",
               "gripper_open", "gripper_close", "return_home"):
    decision = gate_action(action, needs_scan)
    check(f"{action} bloqueada sin inventario", decision.allowed is False)
    check(f"{action} sugiere actualizar cobertura", decision.suggested_action == "explore_environment")

# 3. Con inventario util: acciones sobre objetos habilitadas.
check("entorno reconocido con inventario util", is_scan_ready(ready))
for action in ("find_visual_target", "push_object", "press_button"):
    check(f"{action} habilitada con inventario", gate_action(action, ready).allowed)

# 4. Inventario caducado obliga a actualizar o recuperar cobertura.
stale = ScanGateInputs(inventory_available=True, detection_count=3, inventory_age_s=120.0)
check("inventario caducado -> SCAN_STALE",
      evaluate_scan_phase(stale) is ScanPhase.SCAN_STALE)
check("objeto bloqueado con inventario caducado",
      gate_action("approach_marker", stale).allowed is False)

# 5. Accion desconocida es fail-closed.
check("accion desconocida fail-closed",
      gate_action("teleport_to_moon", needs_scan).allowed is False)

if failures:
    print(f"[FAIL] {len(failures)} comprobaciones fallaron: {failures}")
    raise SystemExit(1)
print("[PASS] Contrato inventory-readiness coherente: inventario util antes de actuar.")
PY
