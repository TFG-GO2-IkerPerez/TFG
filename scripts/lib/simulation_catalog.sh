#!/usr/bin/env bash

# Read-only bridge from shell smokes to the canonical Python geometry catalog.
# Keeping coordinates out of individual scripts prevents tests from drifting
# when a traversable floor target is repositioned.
tfg_sim_station_xy() {
  local repo_root="$1"
  local station_name="$2"
  local python_bin="${TFG_PYTHON_BIN:-$repo_root/.venv/bin/python}"
  if [[ ! -x "$python_bin" ]]; then
    python_bin="$(command -v python3)"
  fi
  PYTHONPATH="$repo_root/ros2_ws/src/core/intent_parser${PYTHONPATH:+:$PYTHONPATH}" \
    "$python_bin" - "$station_name" <<'PY'
import math
import sys

from intent_parser.reference_catalog import REFERENCE_STATION_POSES

station_name = sys.argv[1]
try:
    x_m, y_m, _yaw_deg = REFERENCE_STATION_POSES[station_name]
except KeyError as exc:
    raise SystemExit(f"Unknown simulation station: {station_name}") from exc
if not all(math.isfinite(value) for value in (x_m, y_m)):
    raise SystemExit(f"Non-finite simulation station: {station_name}")
print(f"{x_m:.6f} {y_m:.6f}")
PY
}
