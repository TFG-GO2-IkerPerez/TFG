#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
port="${TFG_CONTROL_CENTER_GRAPHICAL_PORT:-18130}"
host="127.0.0.1"
base_url="http://${host}:${port}"
api_base="${base_url}/api/control"
scenario="${TFG_CONTROL_CENTER_GRAPHICAL_SCENARIO:-lab_basic}"
backend="${TFG_CONTROL_CENTER_GRAPHICAL_BACKEND:-mock}"
stop_timeout="${TFG_CONTROL_CENTER_GRAPHICAL_STOP_TIMEOUT:-45}"
timestamp="$(date +%Y%m%d-%H%M%S)"
log_dir="$repo_root/var/control_center/graphical-smokes/$timestamp"
mkdir -p "$log_dir"

center_pid=""

log() {
  printf '[%s] %s\n' "$(date +%H:%M:%S)" "$*"
}

fail() {
  log "FAIL: $*"
  exit 1
}

require_cmd() {
  command -v "$1" >/dev/null 2>&1 || fail "Comando requerido no disponible: $1"
}

cleanup() {
  log "Limpieza final del smoke grafico"
  curl -fsS -X POST "$api_base/stop" >"$log_dir/final_stop.json" 2>"$log_dir/final_stop.err" || true
  if [[ -n "$center_pid" ]] && kill -0 "$center_pid" >/dev/null 2>&1; then
    kill "$center_pid" >/dev/null 2>&1 || true
    wait "$center_pid" >/dev/null 2>&1 || true
  fi
  fuser -k "${port}/tcp" >/dev/null 2>&1 || true
}
trap cleanup EXIT

json_get() {
  local expression="$1"
  python3 -c "import json,sys; d=json.load(sys.stdin); print($expression)"
}

post_json() {
  local path="$1"
  local payload="$2"
  local out="$3"
  curl -fsS -X POST -H 'Content-Type: application/json' -d "$payload" "$api_base/$path" >"$out"
}

wait_http() {
  local deadline=$((SECONDS + 70))
  while (( SECONDS < deadline )); do
    if curl -fsS "$api_base/health" >"$log_dir/health.json" 2>/dev/null; then
      return 0
    fi
    sleep 1
  done
  return 1
}

visual_residuals() {
  ps -ef | grep -E 'gzserver|gzclient|rviz2.*voice_nav2_sim_demo|run_voice_nav2_demo' | grep -v grep || true
}

wait_no_visual_residuals() {
  local deadline=$((SECONDS + stop_timeout))
  residual="$(visual_residuals)"
  while [[ -n "$residual" && $SECONDS -lt $deadline ]]; do
    sleep 1
    residual="$(visual_residuals)"
  done
  [[ -z "$residual" ]]
}

require_cmd curl
require_cmd python3
require_cmd bash
require_cmd ps
[[ "$stop_timeout" =~ ^[1-9][0-9]*$ ]] || \
  fail "TFG_CONTROL_CENTER_GRAPHICAL_STOP_TIMEOUT debe ser un entero positivo."

if [[ -z "${DISPLAY:-}" && -z "${WAYLAND_DISPLAY:-}" ]]; then
  fail "No hay DISPLAY/WAYLAND_DISPLAY. Ejecuta este smoke desde la sesion grafica GNOME."
fi

cd "$repo_root"

if ss -ltn 2>/dev/null | grep -q ":${port} "; then
  fail "Puerto $port ocupado. Exporta TFG_CONTROL_CENTER_GRAPHICAL_PORT para usar otro."
fi

log "Smoke grafico Centro de Control TFG"
log "Puerto: $port"
log "Logs: $log_dir"
log "DISPLAY=${DISPLAY:-<unset>} WAYLAND_DISPLAY=${WAYLAND_DISPLAY:-<unset>}"

./scripts/tfg_control_center.sh --host "$host" --port "$port" --no-browser \
  >"$log_dir/control_center.out.log" 2>"$log_dir/control_center.err.log" &
center_pid="$!"

wait_http || {
  tail -n 80 "$log_dir/control_center.out.log" || true
  tail -n 80 "$log_dir/control_center.err.log" || true
  fail "El Centro grafico no respondio en $api_base/health"
}

curl -fsS "$api_base/state" >"$log_dir/state_initial.json"
display_available="$(json_get 'str(d.get("display", {}).get("available", False)).lower()' <"$log_dir/state_initial.json")"
[[ "$display_available" == "true" ]] || fail "El Centro no detecta sesion grafica disponible."
log "Sesion grafica OK"

post_json "runtime-config" \
  '{"ros_domain_id":"42","rmw_implementation":"rmw_cyclonedds_cpp","ros_localhost_only":"1"}' \
  "$log_dir/runtime_config.json"
log "Runtime ROS local aislado configurado para smoke grafico"

post_json "start-simulation" \
  "{\"scenario\":\"$scenario\",\"backend\":\"$backend\",\"visualizers\":true,\"rebuild_gateway\":false,\"force_stop_existing\":true}" \
  "$log_dir/start_simulation.json"

ready="no"
for index in $(seq 1 150); do
  curl -fsS "$api_base/state" >"$log_dir/state_runtime.json"
  mode="$(json_get 'd.get("mode")' <"$log_dir/state_runtime.json")"
  operation="$(json_get 'd.get("operation")' <"$log_dir/state_runtime.json")"
  status="$(json_get 'd.get("status")' <"$log_dir/state_runtime.json")"
  log "Runtime $index: $mode / $operation / $status"
  if [[ "$mode" == "SIMULATION" && "$operation" == "running" && "$status" == "ready" ]]; then
    ready="yes"
    break
  fi
  if [[ "$status" == "error" ]]; then
    cat "$log_dir/state_runtime.json"
    fail "La simulacion grafica entro en error."
  fi
  sleep 2
done
[[ "$ready" == "yes" ]] || fail "La simulacion grafica no llego a ready/running."

sleep 8
ps -ef | grep -E 'gzclient|rviz2.*voice_nav2_sim_demo' | grep -v grep >"$log_dir/visual_processes.txt" || true
grep -q 'gzclient' "$log_dir/visual_processes.txt" || fail "No se detecto gzclient abierto."
grep -q 'rviz2' "$log_dir/visual_processes.txt" || fail "No se detecto RViz2 abierto."
log "Visualizadores nativos detectados"

curl -fsS -X POST "$api_base/emergency-stop" >"$log_dir/emergency_stop.json"
emergency_operation="$(json_get 'd.get("state", {}).get("operation")' <"$log_dir/emergency_stop.json")"
emergency_status="$(json_get 'd.get("state", {}).get("status")' <"$log_dir/emergency_stop.json")"
[[ "$emergency_operation" == "emergency_stop" ]] || \
  fail "La parada roja no dejo operation=emergency_stop."
[[ "$emergency_status" == "blocked" ]] || \
  fail "La parada roja no dejo status=blocked."
log "Parada roja confirmada por el Centro de Control"
curl -fsS -X POST "$api_base/stop" >"$log_dir/stop_after_emergency.json"
stop_mode="$(json_get 'd.get("mode")' <"$log_dir/stop_after_emergency.json")"
stop_operation="$(json_get 'd.get("operation")' <"$log_dir/stop_after_emergency.json")"
[[ "$stop_mode" == "IDLE" && "$stop_operation" == "idle" ]] || \
  fail "El cierre posterior a emergencia no devolvio IDLE/idle."
log "Cierre operativo posterior a emergencia confirmado"
residual=""
if ! wait_no_visual_residuals; then
  printf '%s\n' "$residual" >"$log_dir/residual_processes.txt"
  fail "Quedaron procesos residuales. Revisa $log_dir/residual_processes.txt"
fi
log "Cierre grafico sin residuos confirmado"

cat >"$log_dir/summary.json" <<EOF
{
  "status": "PASS",
  "port": $port,
  "scenario": "$scenario",
  "backend": "$backend",
  "emergency_stop_verified": true,
  "runtime_stop_verified": true,
  "log_dir": "$log_dir",
  "timestamp": "$timestamp"
}
EOF

log "PASS smoke_tfg_control_center_graphical"
