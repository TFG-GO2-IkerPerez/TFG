#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
output_dir="$repo_root/var/host_audit/latest"
python_bin="$repo_root/.venv/bin/python"
mkdir -p "$output_dir"

if [[ -f "$repo_root/scripts/source_unitree_go2_env.sh" ]]; then
  # shellcheck disable=SC1090
  . "$repo_root/scripts/source_unitree_go2_env.sh"
fi

status="PASS"
checks_file="$(mktemp)"
trap 'rm -f "$checks_file"' EXIT

append_check() {
  local level="$1"
  local name="$2"
  local detail="$3"
  python3 - <<'PY' "$checks_file" "$level" "$name" "$detail"
import json
import pathlib
import sys

path = pathlib.Path(sys.argv[1])
records = json.loads(path.read_text(encoding="utf-8")) if path.exists() and path.stat().st_size else []
records.append({"name": sys.argv[3], "status": sys.argv[2], "detail": sys.argv[4]})
path.write_text(json.dumps(records, ensure_ascii=False), encoding="utf-8")
PY
  if [[ "$level" == "FAIL" ]]; then
    status="FAIL"
  elif [[ "$level" == "WARN" && "$status" != "FAIL" ]]; then
    status="WARN"
  fi
}

require_file() {
  local file_path="$1"
  if [[ -e "$file_path" ]]; then
    append_check "PASS" "file:${file_path#$repo_root/}" "$file_path"
  else
    append_check "FAIL" "file:${file_path#$repo_root/}" "No existe."
  fi
}

require_command() {
  local cmd="$1"
  if command -v "$cmd" >/dev/null 2>&1; then
    append_check "PASS" "command:${cmd}" "$(command -v "$cmd")"
  else
    append_check "FAIL" "command:${cmd}" "No instalado en PATH."
  fi
}

require_python_bin() {
  if [[ -x "$python_bin" ]]; then
    append_check "PASS" "python_bin" "$python_bin"
  else
    append_check "FAIL" "python_bin" "No existe .venv/bin/python. Ejecuta ./scripts/bootstrap_go2_camera_host.sh"
  fi
}

require_python_import() {
  local import_name="$1"
  if [[ ! -x "$python_bin" ]]; then
    append_check "FAIL" "python:${import_name}" "Sin .venv/bin/python"
    return
  fi
  if "$python_bin" -c "import ${import_name}" >/dev/null 2>&1; then
    append_check "PASS" "python:${import_name}" "Import correcto."
  else
    append_check "FAIL" "python:${import_name}" "Import fallido."
  fi
}

require_file "$repo_root/tools/go2_front_camera_bridge.py"
require_file "$repo_root/scripts/go2_front_camera_bridge.sh"
require_file "$repo_root/scripts/go2_front_camera_rviz.sh"
require_file "$repo_root/config/rviz/go2_front_camera.rviz"
require_command rviz2
require_command ros2
require_python_bin
require_python_import unitree_sdk2py
require_python_import cyclonedds
require_python_import cv2
require_python_import numpy
require_python_import rclpy
require_python_import sensor_msgs.msg
require_python_import unitree_sdk2py.core.channel
require_python_import unitree_sdk2py.go2.video.video_client
require_python_import unitree_sdk2py.idl.unitree_go.msg.dds_._Go2FrontVideoData_

if [[ -n "${TFG_UNITREE_ROS2_SETUP_LOADED:-}" ]]; then
  append_check "PASS" "unitree_ros_workspace" "$TFG_UNITREE_ROS2_SETUP_LOADED"
else
  append_check "PASS" "unitree_ros_workspace" "No cargado; no es obligatorio para el bridge de camara host-only."
fi

headless_session="false"
if [[ -n "${SSH_CONNECTION:-}" || -n "${SSH_TTY:-}" ]]; then
  headless_session="true"
elif [[ -z "${DISPLAY:-}" && -z "${WAYLAND_DISPLAY:-}" ]]; then
  headless_session="true"
fi

if [[ "$headless_session" == "true" ]]; then
  append_check "SKIP" "graphics_session" "Sesion SSH/headless; RViz se valida solo en escritorio local."
else
  append_check "PASS" "graphics_session" "Sesion grafica local detectada."
fi

if [[ -x "$python_bin" ]]; then
  if bash -lc "cd '$repo_root' && source ./scripts/source_unitree_go2_env.sh && '$python_bin' ./tools/go2_front_camera_bridge.py --self-test" >/dev/null 2>&1; then
    append_check "PASS" "bridge_selftest" "Pipeline local de imagen y publicacion ROS correcto."
  else
    append_check "FAIL" "bridge_selftest" "Self-test fallido."
  fi
fi

summary_json="$output_dir/go2_camera_host_summary.json"
summary_txt="$output_dir/go2_camera_host_summary.txt"

python3 - <<'PY' "$checks_file" "$summary_json" "$summary_txt" "$status"
import json
import pathlib
import sys

checks = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
report = {
    "overall_status": sys.argv[4],
    "profile": "go2_camera_host",
    "checks": checks,
}
pathlib.Path(sys.argv[2]).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
lines = [f"[{item['status']}] {item['name']}: {item['detail']}" for item in checks]
pathlib.Path(sys.argv[3]).write_text("\n".join(lines) + "\n", encoding="utf-8")
print(json.dumps(report, ensure_ascii=False, indent=2))
PY

if [[ "$status" == "FAIL" ]]; then
  exit 1
fi
