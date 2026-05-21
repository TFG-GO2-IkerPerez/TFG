#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
latest_dir="$repo_root/var/voice_nav2_demo/latest"
pid_file="$latest_dir/pids.env"

echo "[TFG] Parando demo voz + TurtleBot/Nav2"

docker compose -f "$repo_root/compose/compose.yaml" --profile hw-release down >/dev/null 2>&1 || true

if [[ -f "$pid_file" ]]; then
  while IFS='=' read -r name pid; do
    [[ -n "${pid:-}" ]] || continue
    if kill -0 "$pid" >/dev/null 2>&1; then
      echo "[TFG] Terminando $name ($pid)"
      kill "$pid" >/dev/null 2>&1 || true
    fi
  done <"$pid_file"
fi

pkill -f "tb3_simulation_launch.py" >/dev/null 2>&1 || true
pkill -f "turtlebot3_world.launch.py" >/dev/null 2>&1 || true
pkill -f "turtlebot3_gazebo" >/dev/null 2>&1 || true
pkill -f "voice_nav2_sim_demo.launch.py" >/dev/null 2>&1 || true
pkill -f "turtlebot_hri_adapter" >/dev/null 2>&1 || true
pkill -f "voice_orchestrator" >/dev/null 2>&1 || true
pkill -f "rviz2" >/dev/null 2>&1 || true
pkill -f "gzserver" >/dev/null 2>&1 || true
pkill -f "gzclient" >/dev/null 2>&1 || true
pkill -f "spawn_entity.py" >/dev/null 2>&1 || true
pkill -f "robot_state_publisher" >/dev/null 2>&1 || true
pkill -f "map_server" >/dev/null 2>&1 || true
pkill -f "amcl" >/dev/null 2>&1 || true
pkill -f "controller_server" >/dev/null 2>&1 || true
pkill -f "planner_server" >/dev/null 2>&1 || true
pkill -f "smoother_server" >/dev/null 2>&1 || true
pkill -f "behavior_server" >/dev/null 2>&1 || true
pkill -f "bt_navigator" >/dev/null 2>&1 || true
pkill -f "waypoint_follower" >/dev/null 2>&1 || true
pkill -f "velocity_smoother" >/dev/null 2>&1 || true
if command -v ros2 >/dev/null 2>&1; then
  ros2 daemon stop >/dev/null 2>&1 || true
fi
echo "[PASS] Demo parada"
