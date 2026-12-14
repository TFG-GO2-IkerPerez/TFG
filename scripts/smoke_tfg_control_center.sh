#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
port="${TFG_CONTROL_CENTER_SMOKE_PORT:-18110}"
host="127.0.0.1"
base_url="http://${host}:${port}"
api_base="${base_url}/api/control"
timestamp="$(date +%Y%m%d-%H%M%S)"
log_dir="$repo_root/var/control_center/smokes/$timestamp"
mkdir -p "$log_dir"

center_pid=""
runtime_config_file="$repo_root/var/control_center/runtime_config.json"
runtime_config_backup="$log_dir/runtime_config.before.json"
runtime_config_had_file="no"
if [[ -f "$runtime_config_file" ]]; then
  cp "$runtime_config_file" "$runtime_config_backup"
  runtime_config_had_file="yes"
fi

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
  log "Limpieza final del smoke"
  curl -fsS -X POST "$api_base/stop" >"$log_dir/final_stop.json" 2>"$log_dir/final_stop.err" || true
  # Ctrl-C can terminate the Control Center before the HTTP stop reaches it.
  # The canonical stop is idempotent and owns the complete detached ROS tree.
  "$repo_root/scripts/stop_voice_nav2_demo.sh" \
    >"$log_dir/fallback_stop.log" 2>&1 || true
  if [[ -n "$center_pid" ]] && kill -0 "$center_pid" >/dev/null 2>&1; then
    kill "$center_pid" >/dev/null 2>&1 || true
    wait "$center_pid" >/dev/null 2>&1 || true
  fi
  if [[ "$runtime_config_had_file" == "yes" ]]; then
    cp "$runtime_config_backup" "$runtime_config_file" || true
  else
    rm -f "$runtime_config_file"
  fi
}
trap cleanup EXIT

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

require_cmd curl
require_cmd python3
require_cmd bash

cd "$repo_root"

if ss -ltn 2>/dev/null | grep -q ":${port} "; then
  fail "Puerto $port ocupado. Exporta TFG_CONTROL_CENTER_SMOKE_PORT para usar otro."
fi

log "Smoke Centro de Control TFG"
log "Puerto: $port"
log "Logs: $log_dir"

./scripts/tfg_control_center.sh --host "$host" --port "$port" --no-browser \
  >"$log_dir/control_center.out.log" 2>"$log_dir/control_center.err.log" &
center_pid="$!"

wait_http || {
  tail -n 80 "$log_dir/control_center.out.log" || true
  tail -n 80 "$log_dir/control_center.err.log" || true
  fail "El Centro de Control no respondio en $api_base/health"
}
log "Health OK"
[[ -s "$repo_root/var/control_center/control_center.pid" ]] || fail "No existe PID file del Centro de Control."

curl -fsS "$base_url/control" >"$log_dir/control.html"
grep -q 'Centro de Control' "$log_dir/control.html" || fail "La UI no contiene titulo esperado."
grep -q 'class="panel hri-console"' "$log_dir/control.html" || fail "La UI no contiene consola HRI."
grep -q 'id="scenario-select"' "$log_dir/control.html" || fail "La UI no contiene selector de escenarios."
grep -q 'id="start-simulation-button"' "$log_dir/control.html" || fail "La UI no contiene el arranque completo."
grep -q 'class="panel runtime-monitor"' "$log_dir/control.html" || fail "La UI no contiene monitor de runtime."
grep -q 'id="runtime-event-list"' "$log_dir/control.html" || fail "La UI no contiene actividad de runtime."
grep -q 'id="release-summary"' "$log_dir/control.html" || fail "La UI no contiene resumen del gate release."
grep -q 'id="go2-readiness-summary"' "$log_dir/control.html" || fail "La UI no contiene resumen de readiness Go2."
log "HTML /control OK"

curl -fsS "$api_base/state" >"$log_dir/state_initial.json"
python3 - "$log_dir/state_initial.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert d["mode"] in {"IDLE", "HARDWARE_SAFE_LAB", "HARDWARE_MICRO_LAB", "HARDWARE_MAPPED_LAB", "HARDWARE_FULL_LAB", "SIMULATION"}
assert "real_mode_policies" in d["commands"]
assert d["release_gate"]["schema"] == "tfg.control_center.hri_offline_release.v2"
assert "status" in d["release_gate"]
assert "summary_path" in d["release_gate"]
assert d["go2_readiness"]["schema"] == "tfg.control_center.go2_static_readiness.v1"
assert "status" in d["go2_readiness"]
assert "summary_path" in d["go2_readiness"]
assert d["ui_locks"]["can_start_simulation"] is True
assert d["ui_locks"]["can_stop"] is False
PY
log "State inicial OK"

curl -fsS "$api_base/diagnostics" >"$log_dir/diagnostics.json"
python3 - "$log_dir/diagnostics.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
for key in ("git", "docker", "ros", "environment"):
    assert key in d, key
PY
log "Diagnostico OK"

curl -fsS "$api_base/contracts" >"$log_dir/contracts_initial.json"
python3 - "$log_dir/contracts_initial.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
for key in ("action_contract", "runtime_contract", "go2_real_adapter_contract", "hri_contract_audit"):
    assert key in d["contracts"], key
PY
log "Contratos iniciales OK"

curl -fsS "$api_base/resources" >"$log_dir/resources.json"
python3 - "$log_dir/resources.json" <<'PY'
import json
import sys

d = json.load(open(sys.argv[1], encoding="utf-8"))
assert d.get("schema") == "tfg.control_center.resources.v1", d.get("schema")
policy = d.get("policy") or {}
assert policy.get("gpu_reset_allowed") is False, policy
assert policy.get("shutdown_action") == "terminate_owned_processes_only", policy
assert policy.get("cloud_required") is False, policy
ram = d.get("ram") or {}
gpu = d.get("gpu") or {}
assert isinstance(ram.get("available"), bool), ram
assert isinstance(gpu.get("available"), bool), gpu
assert isinstance(gpu.get("warnings", []), list), gpu
if gpu.get("available"):
    devices = gpu.get("devices") or []
    assert devices, gpu
    first = devices[0]
    assert "memory_total_mib" in first, first
    assert "memory_used_mib" in first, first
PY
log "Recursos GPU/RAM OK"

post_json "runtime-config" '{"ros_domain_id":"42","rmw_implementation":"rmw_cyclonedds_cpp","ros_localhost_only":"1","target_mode":"SIMULATION","default_scenario":"lab_basic","default_backend":"mock","go2_interface":"enp2s0"}' "$log_dir/runtime_config.json"
python3 - "$log_dir/runtime_config.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert d["ros_domain_id"] == "42"
assert d["rmw_implementation"] == "rmw_cyclonedds_cpp"
PY
log "Configuracion runtime OK"

safe_status="$(curl -s -o "$log_dir/real_safe_rejected.json" -w '%{http_code}' \
  -X POST -H 'Content-Type: application/json' \
  -d '{"mode":"HARDWARE_SAFE_LAB"}' "$api_base/real-mode")"
[[ "$safe_status" == "409" ]] || \
  fail "Verificar modo seguro sin runtime debia rechazar 409 y devolvio $safe_status"
grep -Eiq 'no cambia el proceso activo|launcher presencial|centro lanzo' \
  "$log_dir/real_safe_rejected.json" || \
  fail "El rechazo seguro sin runtime no explica que el selector no lanza procesos."

micro_status="$(curl -s -o "$log_dir/real_micro_rejected.json" -w '%{http_code}' \
  -X POST -H 'Content-Type: application/json' \
  -d '{"mode":"HARDWARE_MICRO_LAB"}' "$api_base/real-mode")"
[[ "$micro_status" == "409" ]] || fail "Micro sin confirmacion debia rechazar 409 y devolvio $micro_status"

micro_armed_status="$(curl -s -o "$log_dir/real_micro_armed.json" -w '%{http_code}' \
  -X POST -H 'Content-Type: application/json' \
  -d '{"mode":"HARDWARE_MICRO_LAB","confirm_physical_presence":true}' "$api_base/real-mode")"
[[ "$micro_armed_status" == "409" ]] || \
  fail "Micro sin gates v2 debia permanecer bloqueado y devolvio $micro_armed_status"
grep -Eiq 'no cambia el proceso activo|launcher presencial|bloqueado' \
  "$log_dir/real_micro_armed.json" || \
  fail "El rechazo del micro no explica el bloqueo fail-closed."
log "Modos reales: selector sin runtime bloqueado fail-closed OK"

post_json "evidence/export" '{"tests":[],"include_diagnostics":true}' "$log_dir/evidence.json"
python3 - "$log_dir/evidence.json" <<'PY'
import json, os, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
zip_path = d.get("zip")
contracts_path = os.path.join(d.get("directory", ""), "contracts.json")
assert zip_path and os.path.exists(zip_path), zip_path
assert os.path.exists(contracts_path), contracts_path
PY
log "Evidencia OK"

post_json "start-simulation" '{"scenario":"lab_basic","backend":"mock","visualizers":false,"rebuild_gateway":false,"force_stop_existing":true}' "$log_dir/start_simulation.json"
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
    fail "La simulacion entro en error."
  fi
  sleep 2
done
[[ "$ready" == "yes" ]] || fail "La simulacion no llego a ready/running."
log "Start simulation OK"

curl --max-time 4 -fsS -N "$api_base/events?last_id=0" \
  >"$log_dir/control_events.sse" 2>"$log_dir/control_events.err" || true
python3 - "$log_dir/control_events.sse" <<'PY'
import json
import sys
from pathlib import Path

events = []
for line in Path(sys.argv[1]).read_text(encoding="utf-8").splitlines():
    if not line.startswith("data:"):
        continue
    try:
        events.append(json.loads(line.split("data:", 1)[1].strip()))
    except json.JSONDecodeError:
        pass
messages = {str(event.get("message", "")) for event in events}
expected = {
    "Paquetes ROS preparados.",
    "Gazebo listo para insertar el robot.",
    "Cadena de seguridad /cmd_vel_safe lista.",
    "Nav2 operativo y pose inicial publicada.",
    "Voice Gateway arrancando en red local.",
    "Demo lista.",
}
missing = sorted(expected - messages)
assert not missing, {"missing": missing, "messages": sorted(messages)}
PY
log "Eventos de arranque OK"

curl -fsS "$api_base/contracts" >"$log_dir/contracts_runtime.json"
python3 - "$log_dir/contracts_runtime.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
action = d["contracts"]["action_contract"]
assert action["available"] is True, action
assert d["summary"]["actions"] > 0, d["summary"]
PY
log "Contratos runtime OK"

post_json "rosbag/start" '{"preset":"simulation_core","label":"control-center-smoke"}' "$log_dir/rosbag_start.json"
sleep 4
curl -fsS -X POST "$api_base/rosbag/stop" >"$log_dir/rosbag_stop.json"
python3 - "$log_dir/rosbag_stop.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert "closed" in d
PY
log "rosbag2 OK"

curl -fsS -X POST "$api_base/stop" >"$log_dir/stop.json"
sleep 3
residual="$(ps -ef | grep -E 'gzserver|gzclient|rviz2.*voice_nav2_sim_demo|run_voice_nav2_demo' | grep -v grep || true)"
if [[ -n "$residual" ]]; then
  printf '%s\n' "$residual" >"$log_dir/residual_processes.txt"
  fail "Quedaron procesos residuales. Revisa $log_dir/residual_processes.txt"
fi
log "Stop limpio OK"

cat >"$log_dir/summary.json" <<EOF
{
  "status": "PASS",
  "port": $port,
  "log_dir": "$log_dir",
  "timestamp": "$timestamp"
}
EOF

log "PASS smoke_tfg_control_center"
