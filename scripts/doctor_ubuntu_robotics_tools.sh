#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
output_dir="$repo_root/var/host_audit/latest"
mkdir -p "$output_dir"

if [[ -f "$repo_root/scripts/source_ros_env.sh" ]]; then
  # shellcheck disable=SC1090
  . "$repo_root/scripts/source_ros_env.sh"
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

require_command() {
  local cmd="$1"
  if command -v "$cmd" >/dev/null 2>&1; then
    append_check "PASS" "command:${cmd}" "$(command -v "$cmd")"
  else
    append_check "FAIL" "command:${cmd}" "No instalado en PATH."
  fi
}

require_pkg() {
  local pkg="$1"
  if ros2 pkg prefix "$pkg" >/dev/null 2>&1; then
    append_check "PASS" "package:${pkg}" "$(ros2 pkg prefix "$pkg")"
  else
    append_check "FAIL" "package:${pkg}" "No visible desde ros2 pkg prefix."
  fi
}

optional_pkg() {
  local pkg="$1"
  if ros2 pkg prefix "$pkg" >/dev/null 2>&1; then
    append_check "PASS" "package:${pkg}" "$(ros2 pkg prefix "$pkg")"
  else
    append_check "WARN" "package:${pkg}" "No visible desde ros2 pkg prefix."
  fi
}

headless_session="false"
if [[ -n "${SSH_CONNECTION:-}" || -n "${SSH_TTY:-}" ]]; then
  headless_session="true"
elif [[ -z "${DISPLAY:-}" && -z "${WAYLAND_DISPLAY:-}" ]]; then
  headless_session="true"
fi

if [[ "$headless_session" == "true" ]]; then
  append_check "SKIP" "graphics_session" "Sesion SSH o headless; la GUI local se valida aparte."
else
  append_check "PASS" "graphics_session" "Sesion grafica local detectada."
fi

require_command ros2
require_command gazebo
require_command rviz2
require_pkg nav2_bringup
require_pkg slam_toolbox
require_pkg aruco_ros
require_pkg aruco_opencv
require_pkg xacro
require_pkg usb_cam
require_pkg rqt_image_view
require_pkg turtlebot3_gazebo
require_pkg turtlebot3_description
require_pkg turtlebot3_bringup
require_pkg gazebo_ros
optional_pkg moveit_ros_move_group
optional_pkg moveit_setup_assistant

if command -v glxinfo >/dev/null 2>&1; then
  if [[ "$headless_session" == "true" ]]; then
    append_check "SKIP" "opengl_renderer" "Renderer OpenGL se valida en sesion local."
  elif glx_output="$(glxinfo -B 2>/dev/null)"; then
    renderer="$(printf '%s\n' "$glx_output" | awk -F': ' '/OpenGL renderer string/{print $2; exit}')"
    append_check "PASS" "opengl_renderer" "${renderer:-renderer desconocido}"
  else
    append_check "WARN" "opengl_renderer" "glxinfo -B no ha devuelto informacion util."
  fi
fi

tb3_model="${TURTLEBOT3_MODEL:-}"
if [[ -n "$tb3_model" ]]; then
  append_check "PASS" "env:TURTLEBOT3_MODEL" "$tb3_model"
else
  append_check "PASS" "env:TURTLEBOT3_MODEL" "waffle por defecto en smoke_nav2_sim.sh"
fi

localhost_only="${ROS_LOCALHOST_ONLY:-}"
if [[ "$localhost_only" == "1" ]]; then
  append_check "PASS" "env:ROS_LOCALHOST_ONLY" "$localhost_only"
elif [[ -n "$localhost_only" ]]; then
  append_check "PASS" "env:ROS_LOCALHOST_ONLY" "$localhost_only (smoke_nav2_sim.sh puede forzar 1)"
else
  append_check "PASS" "env:ROS_LOCALHOST_ONLY" "Vacio; smoke_nav2_sim.sh fuerza 1 por defecto."
fi

summary_json="$output_dir/robotics_tools_summary.json"
summary_txt="$output_dir/robotics_tools_summary.txt"

python3 - <<'PY' "$checks_file" "$summary_json" "$summary_txt" "$status"
import json
import pathlib
import sys

checks = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
report = {
    "overall_status": sys.argv[4],
    "profile": "robotics_tools",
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
