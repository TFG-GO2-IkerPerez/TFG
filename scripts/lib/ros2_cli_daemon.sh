#!/usr/bin/env bash

# ROS2 CLI daemon lifecycle helpers. The Humble daemon can keep stale DDS
# interfaces after Wi-Fi changes and `ros2 daemon stop` can then block forever.

tfg_kill_stale_ros2_cli_daemon() {
  local pid
  while IFS= read -r pid; do
    [[ -n "$pid" ]] || continue
    kill -KILL "$pid" >/dev/null 2>&1 || true
  done < <(pgrep -u "$(id -u)" -f '[r]os2cli.daemon.daemonize' || true)
}

tfg_stop_ros2_cli_daemon() {
  command -v ros2 >/dev/null 2>&1 || return 0
  unset ROS2CLI_NO_DAEMON
  timeout --kill-after=1s 5 ros2 daemon stop >/dev/null 2>&1 || true
  tfg_kill_stale_ros2_cli_daemon
}

tfg_reset_ros2_cli_daemon() {
  command -v ros2 >/dev/null 2>&1 || {
    echo "[FAIL] ros2 no esta disponible para preparar el daemon CLI." >&2
    return 1
  }
  tfg_stop_ros2_cli_daemon
  sleep 0.5
  if ! timeout --kill-after=1s 12 ros2 daemon start >/dev/null 2>&1; then
    echo "[FAIL] ros2 daemon start no respondio en 12s." >&2
    return 1
  fi
  if ! timeout --kill-after=1s 5 ros2 daemon status 2>/dev/null | grep -Fq "running"; then
    echo "[FAIL] El daemon ROS2 CLI no quedo operativo." >&2
    return 1
  fi
  unset ROS2CLI_NO_DAEMON
}
