#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

echo "[TFG] Parando Go2 lab safe voice..."
echo "[WARN] Este comando para procesos del host. NO es una parada fisica ni sustituye el control vendor del Go2."

docker compose -f "$repo_root/compose/compose.yaml" --profile voice stop voice-gateway-mock >/dev/null 2>&1 || true
docker compose -f "$repo_root/compose/compose.yaml" --profile asr-whisper stop voice-gateway-whisper >/dev/null 2>&1 || true
docker compose -f "$repo_root/compose/compose.yaml" --profile asr-openai stop voice-gateway-openai >/dev/null 2>&1 || true
docker compose -f "$repo_root/compose/compose.yaml" --profile hw-release stop voice-gateway-hw-release >/dev/null 2>&1 || true

latest_file="$repo_root/var/go2_lab_safe/latest_path.txt"
if [[ -f "$latest_file" ]]; then
  latest_target="$(cat "$latest_file" || true)"
  pid_file="$latest_target/pids.env"
  if [[ -f "$pid_file" ]]; then
    # shellcheck disable=SC1090
    source "$pid_file"
    if [[ -n "${GO2_RVIZ_PID:-}" ]]; then
      kill "$GO2_RVIZ_PID" >/dev/null 2>&1 || true
    fi
    if [[ -n "${YOLO26_PERCEPTION_PID:-}" ]]; then
      kill "$YOLO26_PERCEPTION_PID" >/dev/null 2>&1 || true
    fi
  fi
fi

pkill -f "tools/go2_front_camera_bridge.py" >/dev/null 2>&1 || true
pkill -f "go2_front_video_relay" >/dev/null 2>&1 || true
pkill -f "perception_bridge.launch.py" >/dev/null 2>&1 || true
pkill -f "yolo26_perception_node" >/dev/null 2>&1 || true

"$repo_root/scripts/stop_local_semantic_model.sh" || true

echo "[PASS] Go2 lab safe voice parado."
