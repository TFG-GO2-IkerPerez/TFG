#!/usr/bin/env bash
# Ensayo en seco (sin robot) de toda la capa de seguridad de movimiento real del
# Go2 (P0-P5 + bridge stub + compositor + integracion end-to-end). Pensado para
# ejecutarse antes de ir al laboratorio: si esto pasa, los contratos offline estan
# verdes y el dia de lab solo queda validar con el robot (ver
# docs/operations/09_go2_real_safety_lab_validation.md).
#
# NO toca el robot, NO publica control: todo es logica pura en transporte audit_log.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

python_bin="${PYTHON:-$repo_root/.venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then
  python_bin="python3"
fi

tests=(
  tests/test_go2_real_motion_safety.py
  tests/test_go2_relative_move.py
  tests/test_go2_obstacle_interlock.py
  tests/test_go2_real_safety_layers_config.py
  tests/test_go2_gesture_catalog.py
  tests/test_go2_diagnostics.py
  tests/test_go2_object_confusion.py
  tests/test_go2_slam_adapter.py
  tests/test_go2_stop_benchmark.py
  tests/test_go2_perception_observation.py
  tests/test_go2_real_state_guards.py
  tests/test_go2_real_deferred_guards.py
  tests/test_go2_motion_safety_gate.py
  tests/test_go2_bridge_translator.py
  tests/test_go2_bridge_webrtc_publisher.py
  tests/test_go2_real_pipeline_integration.py
  tests/test_go2_real_adapter_contract.py
  tests/test_task_manager_runtime.py
)

echo "[TFG] Ensayo en seco de seguridad real Go2 (offline, sin robot)"
echo "[TFG] python: $python_bin"

if "$python_bin" -m pytest "${tests[@]}" -q; then
  echo "[PASS] Capa de seguridad real Go2 verde offline. Listo para validar en lab."
  exit 0
else
  echo "[FAIL] La capa de seguridad real Go2 NO esta verde. No ir al lab hasta resolver."
  exit 1
fi
