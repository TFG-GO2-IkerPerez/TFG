#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
headless="True"
slam_mode="False"
model="${TURTLEBOT3_MODEL:-waffle}"
localhost_mode="yes"
timeout_seconds=""
declare -a extra_args=()

usage() {
  cat <<EOF
Uso:
  ./scripts/smoke_nav2_sim.sh [--gui|--headless] [--slam|--no-slam] [--model waffle|burger|waffle_pi] [--localhost-only|--no-localhost-only] [--timeout segundos] [-- <args extra>]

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
    --timeout)
      [[ $# -ge 2 ]] || { echo "Falta valor para --timeout" >&2; exit 1; }
      timeout_seconds="$2"
      shift 2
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

write_local_cyclonedds_profile() {
  local target_file="$1"
  cat >"$target_file" <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<CycloneDDS xmlns="https://cdds.io/config">
  <Domain id="any">
    <General>
      <AllowMulticast>false</AllowMulticast>
    </General>
    <Discovery>
      <ParticipantIndex>auto</ParticipantIndex>
      <MaxAutoParticipantIndex>256</MaxAutoParticipantIndex>
      <Peers>
        <Peer Address="127.0.0.1" />
      </Peers>
    </Discovery>
  </Domain>
</CycloneDDS>
EOF
}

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

if [[ "$localhost_mode" == "yes" ]]; then
  export ROS_LOCALHOST_ONLY=1
fi

export TURTLEBOT3_MODEL="$model"

declare -a gazebo_model_dirs=()
for candidate in /usr/share/gazebo-11/models /usr/share/gazebo-*/models /opt/ros/humble/share/turtlebot3_gazebo/models; do
  for resolved in $candidate; do
    if [[ -d "$resolved" ]]; then
      gazebo_model_dirs+=("$resolved")
    fi
  done
done

if (( ${#gazebo_model_dirs[@]} > 0 )); then
  local_gazebo_model_path="$(IFS=:; echo "${gazebo_model_dirs[*]}")"
  if [[ -n "${GAZEBO_MODEL_PATH:-}" ]]; then
    export GAZEBO_MODEL_PATH="${GAZEBO_MODEL_PATH}:$local_gazebo_model_path"
  else
    export GAZEBO_MODEL_PATH="$local_gazebo_model_path"
  fi
fi

# Evita depender de la base de modelos remota para `ground_plane`, `sun` o
# `turtlebot3_world` durante los smokes locales.
export GAZEBO_MODEL_DATABASE_URI="${GAZEBO_MODEL_DATABASE_URI:-}"

mkdir -p "$repo_root/var/nav2_logs"
timestamp="$(date '+%Y%m%d-%H%M%S')"
safe_mode="headless"
if [[ "$headless" == "False" ]]; then
  safe_mode="gui"
fi
safe_slam="noslam"
if [[ "$slam_mode" == "True" ]]; then
  safe_slam="slam"
fi
log_file="$repo_root/var/nav2_logs/${timestamp}-${safe_mode}-${safe_slam}-${model}.log"
cyclonedds_file=""

if [[ "$localhost_mode" == "yes" ]]; then
  cyclonedds_file="$repo_root/var/nav2_logs/${timestamp}-cyclonedds-local.xml"
  write_local_cyclonedds_profile "$cyclonedds_file"
  export CYCLONEDDS_URI="file://$cyclonedds_file"
fi

printf '[INFO] Nav2 smoke local\n'
printf '[INFO] headless=%s\n' "$headless"
printf '[INFO] slam=%s\n' "$slam_mode"
printf '[INFO] TURTLEBOT3_MODEL=%s\n' "$TURTLEBOT3_MODEL"
printf '[INFO] ROS_LOCALHOST_ONLY=%s\n' "${ROS_LOCALHOST_ONLY:-}"
printf '[INFO] CYCLONEDDS_URI=%s\n' "${CYCLONEDDS_URI:-}"
printf '[INFO] GAZEBO_MODEL_PATH=%s\n' "${GAZEBO_MODEL_PATH:-}"
printf '[INFO] GAZEBO_MODEL_DATABASE_URI=%s\n' "${GAZEBO_MODEL_DATABASE_URI:-}"
printf '[INFO] Log=%s\n' "$log_file"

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

declare -a run_cmd=(ros2 launch nav2_bringup tb3_simulation_launch.py "${launch_args[@]}")
if [[ -n "$timeout_seconds" ]]; then
  run_cmd=(timeout --foreground -s INT "$timeout_seconds" "${run_cmd[@]}")
fi

set +e
"${run_cmd[@]}" 2>&1 | tee "$log_file"
rc=${PIPESTATUS[0]}
set -e

case "$rc" in
  0|124|130|143)
    exit 0
    ;;
  *)
    exit "$rc"
    ;;
esac
