#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
latest_dir="$repo_root/var/voice_nav2_demo/latest"
pid_file="$latest_dir/pids.env"

echo "[TFG] Parando demo voz + TurtleBot/Nav2"

if command -v docker >/dev/null 2>&1; then
  if ! timeout --kill-after=2s 20 docker compose -f "$repo_root/compose/compose.yaml" --profile hw-release down >/dev/null 2>&1; then
    echo "[WARN] docker compose down no respondio en 20s; continuo con limpieza local."
  fi
fi

if [[ -f "$pid_file" ]]; then
  while IFS='=' read -r name pid; do
    [[ -n "${pid:-}" ]] || continue
    if kill -0 "$pid" >/dev/null 2>&1; then
      echo "[TFG] Terminando $name ($pid)"
      kill "$pid" >/dev/null 2>&1 || true
    fi
  done <"$pid_file"
fi

demo_process_patterns=(
  "nav2_bringup bringup_launch.py"
  "bringup_launch.py"
  "tb3_simulation_launch.py"
  "turtlebot3_world.launch.py"
  "turtlebot3_gazebo"
  "voice_nav2_sim_demo.launch.py"
  "turtlebot_hri_adapter"
  "voice_orchestrator"
  "collision_monitor"
  "keepout_mask_server"
  "costmap_filter_info_server"
  "nav2_lifecycle_manager"
  "lifecycle_manager_filters"
  "lifecycle_manager_navigation"
  "rviz2"
  "gzserver"
  "gzclient"
  "spawn_entity.py"
  "robot_state_publisher"
  "map_server"
  "amcl"
  "controller_server"
  "planner_server"
  "smoother_server"
  "behavior_server"
  "bt_navigator"
  "waypoint_follower"
  "velocity_smoother"
)

for pattern in "${demo_process_patterns[@]}"; do
  pkill -TERM -f "$pattern" >/dev/null 2>&1 || true
done

for _ in {1..10}; do
  still_running="no"
  for pattern in "${demo_process_patterns[@]}"; do
    if pgrep -f "$pattern" >/dev/null 2>&1; then
      still_running="yes"
      break
    fi
  done
  [[ "$still_running" == "no" ]] && break
  sleep 0.3
done

forced="no"
for pattern in "${demo_process_patterns[@]}"; do
  if pgrep -f "$pattern" >/dev/null 2>&1; then
    forced="yes"
    pkill -KILL -f "$pattern" >/dev/null 2>&1 || true
  fi
done
if [[ "$forced" == "yes" ]]; then
  echo "[WARN] Se forzo el cierre de procesos Gazebo/Nav2 que no respondieron a SIGTERM."
fi
if command -v ros2 >/dev/null 2>&1; then
  # shellcheck disable=SC1091
  source "$repo_root/scripts/lib/ros2_cli_daemon.sh"
  tfg_stop_ros2_cli_daemon
fi
"$repo_root/scripts/stop_local_semantic_model.sh" || true
echo "[PASS] Demo detenida"
