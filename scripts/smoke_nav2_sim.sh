#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
headless="True"
slam_mode="False"
model="${TURTLEBOT3_MODEL:-waffle}"
localhost_mode="auto"
declare -a extra_args=()

usage() {
  cat <<EOF
Uso:
  ./scripts/smoke_nav2_sim.sh [--gui|--headless] [--slam|--no-slam] [--model waffle|burger|waffle_pi] [--localhost-only|--no-localhost-only] [-- <args extra>]

Ejemplos:
  ./scripts/smoke_nav2_sim.sh
  ./scripts/smoke_nav2_sim.sh --gui
  ./scripts/smoke_nav2_sim.sh --gui --slam
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --gui)
      headless="False"
      shift
      ;;
    --headless)
      headless="True"
      shift
      ;;
    --model)
      [[ $# -ge 2 ]] || { echo "Falta valor para --model" >&2; exit 1; }
      model="$2"
      shift 2
      ;;
    --slam)
      slam_mode="True"
      shift
      ;;
    --no-slam)
      slam_mode="False"
      shift
      ;;
    --localhost-only)
      localhost_mode="yes"
      shift
      ;;
    --no-localhost-only)
      localhost_mode="no"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    --)
      shift
      extra_args+=("$@")
      break
      ;;
    *)
      extra_args+=("$1")
      shift
      ;;
  esac
done

# shellcheck disable=SC1091
source "$repo_root/scripts/source_ros_env.sh"

for pkg in nav2_bringup turtlebot3_gazebo turtlebot3_description gazebo_ros; do
  if ! ros2 pkg prefix "$pkg" >/dev/null 2>&1; then
    echo "Falta el paquete ROS requerido: $pkg" >&2
    echo "Ejecuta primero ./scripts/bootstrap_ubuntu_robotics_tools.sh" >&2
    exit 1
  fi
done

if [[ "$headless" == "False" && -z "${DISPLAY:-}" && -z "${WAYLAND_DISPLAY:-}" ]]; then
  echo "El modo --gui requiere una sesion grafica local en Ubuntu." >&2
  exit 1
fi

if [[ "$localhost_mode" == "yes" || ( "$localhost_mode" == "auto" && -z "${ROS_LOCALHOST_ONLY:-}" ) ]]; then
  export ROS_LOCALHOST_ONLY=1
fi

export TURTLEBOT3_MODEL="$model"

tb3_models_dir="/opt/ros/humble/share/turtlebot3_gazebo/models"
if [[ -d "$tb3_models_dir" ]]; then
  if [[ -n "${GAZEBO_MODEL_PATH:-}" ]]; then
    export GAZEBO_MODEL_PATH="${GAZEBO_MODEL_PATH}:$tb3_models_dir"
  else
    export GAZEBO_MODEL_PATH="$tb3_models_dir"
  fi
fi

mkdir -p "$repo_root/var/nav2_logs"

printf '[INFO] Nav2 smoke local\n'
printf '[INFO] headless=%s\n' "$headless"
printf '[INFO] slam=%s\n' "$slam_mode"
printf '[INFO] TURTLEBOT3_MODEL=%s\n' "$TURTLEBOT3_MODEL"
printf '[INFO] ROS_LOCALHOST_ONLY=%s\n' "${ROS_LOCALHOST_ONLY:-}"
printf '[INFO] GAZEBO_MODEL_PATH=%s\n' "${GAZEBO_MODEL_PATH:-}"

declare -a launch_args=(
  "headless:=${headless}"
  "slam:=${slam_mode}"
)

if [[ "$headless" == "True" ]]; then
  launch_args+=(
    "use_rviz:=False"
    "use_composition:=False"
  )
fi

launch_args+=("${extra_args[@]}")

exec ros2 launch nav2_bringup tb3_simulation_launch.py "${launch_args[@]}"
