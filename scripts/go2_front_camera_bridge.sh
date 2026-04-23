#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
python_bin="$repo_root/.venv/bin/python"
mode="${TFG_GO2_FRONT_CAMERA_MODE:-auto}"
next_is_mode="false"
ros2_ws_setup="$repo_root/ros2_ws/install/setup.bash"
cxx_bridge_exec="$repo_root/ros2_ws/install/go2_video_bridge/lib/go2_video_bridge/go2_front_video_relay"
source_topic="/frontvideostream"
image_topic="/go2/front_camera/image_raw"
frame_id="go2_front_camera"
quality="720"
unsupported_ros_mode="false"
forward_args=()

while [[ $# -gt 0 ]]; do
  arg="$1"
  if [[ "$next_is_mode" == "true" ]]; then
    mode="$arg"
    next_is_mode="false"
    forward_args+=("$arg")
    shift
    continue
  fi

  case "$arg" in
    --mode)
      next_is_mode="true"
      forward_args+=("$arg")
      shift
      ;;
    --source-topic)
      [[ $# -ge 2 ]] || { echo "Falta valor para --source-topic" >&2; exit 1; }
      source_topic="$2"
      forward_args+=("$1" "$2")
      shift 2
      ;;
    --ros-topic)
      [[ $# -ge 2 ]] || { echo "Falta valor para --ros-topic" >&2; exit 1; }
      image_topic="$2"
      forward_args+=("$1" "$2")
      shift 2
      ;;
    --frame-id)
      [[ $# -ge 2 ]] || { echo "Falta valor para --frame-id" >&2; exit 1; }
      frame_id="$2"
      forward_args+=("$1" "$2")
      shift 2
      ;;
    --quality)
      [[ $# -ge 2 ]] || { echo "Falta valor para --quality" >&2; exit 1; }
      quality="$2"
      forward_args+=("$1" "$2")
      shift 2
      ;;
    --interface|--domain)
      forward_args+=("$arg")
      [[ $# -ge 2 ]] || { echo "Falta valor para $arg" >&2; exit 1; }
      forward_args+=("$2")
      shift 2
      ;;
    --timeout|--rpc-timeout|--dds-probe-timeout|--dds-topic|--once|--snapshot)
      unsupported_ros_mode="true"
      forward_args+=("$arg")
      if [[ "$arg" == "--once" ]]; then
        shift
      else
        [[ $# -ge 2 ]] || { echo "Falta valor para $arg" >&2; exit 1; }
        forward_args+=("$2")
        shift 2
      fi
      ;;
    *)
      forward_args+=("$arg")
      shift
      ;;
  esac
done

if [[ "$mode" == "ros" ]]; then
  python_bin="${PYTHON_BIN:-$(command -v python3)}"
fi

if [[ ! -x "$python_bin" ]]; then
  echo "No se encontro el interprete Python requerido: $python_bin" >&2
  exit 1
fi

# shellcheck disable=SC1091
source "$repo_root/scripts/source_unitree_go2_env.sh"

if [[ -f "$ros2_ws_setup" ]]; then
  _tfg_go2_restore_nounset="false"
  case "$-" in
    *u*) _tfg_go2_restore_nounset="true"; set +u ;;
  esac

  # shellcheck disable=SC1090
  source "$ros2_ws_setup"

  if [[ "$_tfg_go2_restore_nounset" == "true" ]]; then
    set -u
  fi
fi

if [[ "$mode" == "ros" ]]; then
  if [[ -x "$cxx_bridge_exec" && "$unsupported_ros_mode" != "true" ]]; then
    exec "$cxx_bridge_exec" --ros-args \
      -p "source_topic:=$source_topic" \
      -p "image_topic:=$image_topic" \
      -p "frame_id:=$frame_id" \
      -p "preferred_quality:=$quality"
  fi
  if ! "$python_bin" -c "import cv2, numpy, rclpy; from unitree_go.msg import Go2FrontVideoData" >/dev/null 2>&1; then
    echo "Falta la pila Python ROS2 para la camara Go2 en el host." >&2
    echo "Verifica source_unitree_go2_env.sh y el workspace Unitree ROS2." >&2
    exit 1
  fi
else
  if ! "$python_bin" -c "import unitree_sdk2py, cyclonedds, cv2, numpy, rclpy" >/dev/null 2>&1; then
    echo "Falta la pila Python de camara Go2 en el host. Ejecuta ./scripts/bootstrap_go2_camera_host.sh" >&2
    exit 1
  fi
fi

exec "$python_bin" "$repo_root/tools/go2_front_camera_bridge.py" "${forward_args[@]}"
