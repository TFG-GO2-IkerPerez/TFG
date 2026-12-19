#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
profile="local-cyclone"
timeout_seconds=20
workspace_overlay="no"

usage() {
  cat <<'EOF'
Uso:
  ./scripts/doctor_gazebo_factory_service.sh [--plain-cyclone] [--workspace-overlay] [--timeout segundos]

Comprueba que Gazebo Classic cargue `gazebo_ros_factory` y exponga
`/spawn_entity`, requisito para insertar el Go2 visual y los escenarios
locales. TurtleBot solo se conserva como perfil de recuperacion explicito.

Opciones:
  --plain-cyclone  Usa CycloneDDS sin XML de descubrimiento local.
  --workspace-overlay  Carga `ros2_ws/install` antes de iniciar Gazebo.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --plain-cyclone)
      profile="plain-cyclone"
      shift
      ;;
    --timeout)
      timeout_seconds="${2:?Falta valor para --timeout}"
      shift 2
      ;;
    --workspace-overlay)
      workspace_overlay="yes"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Argumento no reconocido: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

# shellcheck disable=SC1091
source "$repo_root/scripts/source_ros_env.sh"
if [[ "$workspace_overlay" == "yes" ]]; then
  set +u
  # shellcheck disable=SC1091
  source "$repo_root/ros2_ws/install/setup.bash"
  set -u
  profile="${profile}-overlay"
fi

export RMW_IMPLEMENTATION=rmw_cyclonedds_cpp
export ROS_LOCALHOST_ONLY=1
export ROS_DOMAIN_ID="${TFG_FACTORY_PROBE_DOMAIN_ID:-77}"
export GAZEBO_MODEL_DATABASE_URI="${GAZEBO_MODEL_DATABASE_URI:-}"

timestamp="$(date '+%Y%m%d-%H%M%S')"
log_dir="$repo_root/var/gazebo_factory_probe/$timestamp-$profile"
mkdir -p "$log_dir"

if [[ "$profile" == "plain-cyclone" ]]; then
  unset CYCLONEDDS_URI
else
  cat >"$log_dir/cyclonedds-local.xml" <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<CycloneDDS xmlns="https://cdds.io/config">
  <Domain id="any">
    <General>
      <AllowMulticast>false</AllowMulticast>
    </General>
    <Discovery>
      <ParticipantIndex>auto</ParticipantIndex>
      <MaxAutoParticipantIndex>512</MaxAutoParticipantIndex>
      <Peers>
        <Peer Address="127.0.0.1" />
      </Peers>
    </Discovery>
  </Domain>
</CycloneDDS>
EOF
  export CYCLONEDDS_URI="file://$log_dir/cyclonedds-local.xml"
fi

world="/opt/ros/humble/share/nav2_bringup/worlds/world_only.model"
if [[ ! -f "$world" ]]; then
  world="/usr/share/gazebo-11/worlds/empty.world"
fi

gz_pid=""
cleanup() {
  if [[ -n "$gz_pid" ]]; then
    kill "$gz_pid" >/dev/null 2>&1 || true
    for _ in 1 2 3 4 5; do
      kill -0 "$gz_pid" >/dev/null 2>&1 || break
      sleep 0.2
    done
    if kill -0 "$gz_pid" >/dev/null 2>&1; then
      kill -KILL "$gz_pid" >/dev/null 2>&1 || true
    fi
    wait "$gz_pid" >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

printf '\n[TFG] Doctor gazebo_ros_factory\n'
printf 'Perfil DDS: %s\n' "$profile"
printf 'Overlay:    %s\n' "$workspace_overlay"
printf 'RMW:        %s\n' "$RMW_IMPLEMENTATION"
printf 'Dominio:    %s\n' "$ROS_DOMAIN_ID"
printf 'URI:        %s\n' "${CYCLONEDDS_URI:-<unset>}"
printf 'Log:        %s\n\n' "$log_dir/gzserver.log"

# shellcheck disable=SC1091
source "$repo_root/scripts/lib/ros2_cli_daemon.sh"
tfg_reset_ros2_cli_daemon
export ROS2CLI_NO_DAEMON=1
sleep 1

gzserver --verbose -s libgazebo_ros_init.so -s libgazebo_ros_factory.so "$world" \
  >"$log_dir/gzserver.log" 2>&1 &
gz_pid="$!"

deadline=$((SECONDS + timeout_seconds))
while (( SECONDS < deadline )); do
  if ! kill -0 "$gz_pid" >/dev/null 2>&1; then
    echo "[FAIL] gzserver termino antes de exponer /spawn_entity." >&2
    tail -80 "$log_dir/gzserver.log" >&2 || true
    exit 1
  fi
  timeout --kill-after=1s 4 ros2 service list >"$log_dir/services.txt" 2>"$log_dir/services.err" || true
  if grep -Fx "/spawn_entity" "$log_dir/services.txt" >/dev/null 2>&1; then
    cat >"$log_dir/factory_probe.sdf" <<'EOF'
<?xml version="1.0" ?>
<sdf version="1.6">
  <model name="tfg_factory_probe">
    <static>true</static>
    <link name="link">
      <visual name="visual">
        <geometry><box><size>0.02 0.02 0.02</size></box></geometry>
      </visual>
    </link>
  </model>
</sdf>
EOF
    if timeout --kill-after=1s 12 ros2 run gazebo_ros spawn_entity.py \
      -entity "tfg_factory_probe" \
      -file "$log_dir/factory_probe.sdf" \
      -timeout 8 \
      >"$log_dir/spawn_probe.log" 2>&1; then
      timeout --kill-after=1s 8 ros2 service call /delete_entity gazebo_msgs/srv/DeleteEntity \
        "{name: tfg_factory_probe}" >"$log_dir/delete_probe.log" 2>&1 || true
      echo "[PASS] gazebo_ros_factory inserta modelos mediante /spawn_entity."
      exit 0
    fi
    echo "[FAIL] /spawn_entity figura en el grafo, pero no responde al spawn real." >&2
    cat "$log_dir/spawn_probe.log" >&2 || true
    exit 1
  fi
  sleep 1
done

echo "[FAIL] Gazebo arranco, pero /spawn_entity no aparecio en ${timeout_seconds}s." >&2
echo "Servicios observados:" >&2
grep -E "/gazebo|/spawn|/delete" "$log_dir/services.txt" >&2 || true
echo "Ultimas lineas de gzserver:" >&2
tail -80 "$log_dir/gzserver.log" >&2 || true
exit 1
