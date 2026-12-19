#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
output_dir="$repo_root/var/host_audit/latest"
robot_profile="go2_visual"

usage() {
  cat <<'EOF'
Uso:
  ./scripts/doctor_ubuntu_robotics_tools.sh [--robot-profile go2_visual|turtlebot_legacy]

Go2 visual es el perfil por defecto. Las dependencias TurtleBot solo son
obligatorias al seleccionar --robot-profile turtlebot_legacy.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --robot-profile)
      [[ $# -ge 2 ]] || { echo "Falta valor para --robot-profile" >&2; exit 2; }
      robot_profile="$2"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Opcion no soportada: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

case "$robot_profile" in
  go2_visual|turtlebot_legacy) ;;
  *)
    echo "Perfil de robot no soportado: $robot_profile" >&2
    exit 2
    ;;
esac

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
    append_check "SKIP" "package:${pkg}" "Opcional; no visible desde ros2 pkg prefix."
  fi
}

require_file() {
  local name="$1"
  local path="$2"
  if [[ -f "$path" && -s "$path" ]]; then
    append_check "PASS" "$name" "$path"
  else
    append_check "FAIL" "$name" "Falta el archivo requerido: $path"
  fi
}

require_xml() {
  local name="$1"
  local path="$2"
  if python3 - "$path" <<'PY'
import sys
from xml.etree import ElementTree as ET

ET.parse(sys.argv[1])
PY
  then
    append_check "PASS" "$name" "XML valido: $path"
  else
    append_check "FAIL" "$name" "XML invalido: $path"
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
require_pkg nav2_collision_monitor
require_pkg nav2_lifecycle_manager
require_pkg nav2_map_server
require_pkg slam_toolbox
require_pkg xacro
require_pkg gazebo_ros
require_pkg robot_state_publisher
require_pkg bringup
if [[ "$robot_profile" == "turtlebot_legacy" ]]; then
  require_pkg aruco_ros
  require_pkg aruco_opencv
  require_pkg usb_cam
  require_pkg rqt_image_view
  require_pkg turtlebot3_gazebo
  require_pkg turtlebot3_description
  require_pkg turtlebot3_bringup
else
  optional_pkg aruco_ros
  optional_pkg aruco_opencv
  optional_pkg usb_cam
  optional_pkg rqt_image_view
  append_check "SKIP" "package:turtlebot3_gazebo" "No requerido por go2_visual."
  append_check "SKIP" "package:turtlebot3_description" "No requerido por go2_visual."
  append_check "SKIP" "package:turtlebot3_bringup" "No requerido por go2_visual."

  go2_root="$repo_root/ros2_ws/src/bringup/robot_bringup/models/tfg_go2"
  go2_urdf="$repo_root/ros2_ws/src/bringup/robot_bringup/urdf/go2_visual.urdf.xacro"
  require_file "go2:model_sdf" "$go2_root/model.sdf"
  require_file "go2:model_config" "$go2_root/model.config"
  require_file "go2:urdf_xacro" "$go2_urdf"
  require_file "go2:mesh_body" "$go2_root/meshes/go2/base_0.obj"
  require_file "go2:mesh_foot" "$go2_root/meshes/go2/foot.obj"
  require_file "z1:mesh_base" "$go2_root/meshes/z1/z1_Link00.dae"
  require_file "z1:mesh_gripper" "$go2_root/meshes/z1/z1_GripperMover.dae"
  require_file "go2:license" "$go2_root/LICENSE-UNITREE-ROS-BSD-3-CLAUSE"
  require_file "go2:third_party_notices" "$go2_root/THIRD_PARTY_NOTICES.md"
  require_xml "go2:model_sdf_xml" "$go2_root/model.sdf"
  require_xml "go2:urdf_xacro_xml" "$go2_urdf"
  if grep -Fq '<remapping>cmd_vel:=cmd_vel_safe</remapping>' "$go2_root/model.sdf"; then
    append_check "PASS" "go2:safe_velocity_remap" "El plugin locomotor consume cmd_vel_safe."
  else
    append_check "FAIL" "go2:safe_velocity_remap" "El SDF no remapea cmd_vel a cmd_vel_safe."
  fi
fi
optional_pkg moveit_ros_move_group
optional_pkg moveit_setup_assistant

if command -v glxinfo >/dev/null 2>&1; then
  if [[ "$headless_session" == "true" ]]; then
    append_check "SKIP" "opengl_renderer" "Renderer OpenGL se valida en sesion local."
  elif glx_output="$(glxinfo -B 2>/dev/null)"; then
    renderer="$(printf '%s\n' "$glx_output" | awk -F': ' '/OpenGL renderer string/{print $2; exit}')"
    append_check "PASS" "opengl_renderer" "${renderer:-renderer desconocido}"
  else
    append_check "FAIL" "opengl_renderer" "glxinfo -B no ha devuelto informacion util."
  fi
elif [[ "$headless_session" == "true" ]]; then
  append_check "SKIP" "opengl_renderer" "glxinfo no es necesario en esta sesion headless."
else
  append_check "FAIL" "opengl_renderer" "Falta glxinfo para verificar la sesion grafica local."
fi

append_check "PASS" "robot_profile" "$robot_profile"
tb3_model="${TURTLEBOT3_MODEL:-waffle}"
if [[ "$robot_profile" == "turtlebot_legacy" ]]; then
  append_check "PASS" "env:TURTLEBOT3_MODEL" "$tb3_model"
else
  append_check "SKIP" "env:TURTLEBOT3_MODEL" "No aplica a go2_visual."
fi

localhost_only="${ROS_LOCALHOST_ONLY:-}"
if [[ "$localhost_only" == "1" ]]; then
  append_check "PASS" "env:ROS_LOCALHOST_ONLY" "$localhost_only"
elif [[ -n "$localhost_only" ]]; then
  append_check "PASS" "env:ROS_LOCALHOST_ONLY" "$localhost_only (run_voice_nav2_demo.sh fuerza 1)"
else
  append_check "PASS" "env:ROS_LOCALHOST_ONLY" "Vacio; run_voice_nav2_demo.sh fuerza 1."
fi

summary_json="$output_dir/robotics_tools_summary.json"
summary_txt="$output_dir/robotics_tools_summary.txt"

python3 - <<'PY' "$checks_file" "$summary_json" "$summary_txt" "$status" "$robot_profile"
import json
import pathlib
import sys

checks = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
report = {
    "overall_status": sys.argv[4],
    "profile": "robotics_tools",
    "robot_profile": sys.argv[5],
    "checks": checks,
}
pathlib.Path(sys.argv[2]).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
lines = [f"[{item['status']}] {item['name']}: {item['detail']}" for item in checks]
pathlib.Path(sys.argv[3]).write_text("\n".join(lines) + "\n", encoding="utf-8")
print(json.dumps(report, ensure_ascii=False, indent=2))
PY

if [[ "$status" != "PASS" ]]; then
  exit 1
fi
