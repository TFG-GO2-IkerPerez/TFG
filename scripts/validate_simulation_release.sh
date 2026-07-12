#!/usr/bin/env bash
set -Eeuo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
python_bin="${PYTHON:-${repo_root}/.venv/bin/python}"
include_graphical="true"
plan_only="false"
step_timeout_s="${TFG_SIM_RELEASE_STEP_TIMEOUT:-1800}"
pytest_timeout_s="${TFG_SIM_RELEASE_PYTEST_TIMEOUT:-900}"
heartbeat_s="${TFG_SIM_RELEASE_HEARTBEAT_SECONDS:-20}"
output_dir=""
owned_ports="${TFG_SIM_RELEASE_OWNED_PORTS:-8000,8010,18110,18130}"

usage() {
  cat <<EOF
Uso:
  ./scripts/validate_simulation_release.sh [opciones]

Opciones:
  --headless-only       Omite exclusivamente el smoke grafico Gazebo/RViz2.
  --plan                Muestra la secuencia sin ejecutar procesos.
  --output DIR          Directorio de evidencia. Default: var/simulation_release/<timestamp>.
  --step-timeout SEG    Timeout de smokes ROS. Default: ${step_timeout_s}.
  --pytest-timeout SEG  Timeout de pytest completo. Default: ${pytest_timeout_s}.
  -h, --help            Muestra esta ayuda.

El modo final por defecto exige sesion grafica local. No usa robot real ni
publica en interfaces Unitree. Todos los pasos se ejecutan secuencialmente.
EOF
}

require_positive_integer() {
  local name="$1"
  local value="$2"
  [[ "$value" =~ ^[1-9][0-9]*$ ]] || {
    printf '[FAIL] %s debe ser un entero positivo: %s\n' "$name" "$value" >&2
    exit 2
  }
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --headless-only)
      include_graphical="false"
      shift
      ;;
    --plan)
      plan_only="true"
      shift
      ;;
    --output)
      [[ $# -ge 2 ]] || { printf '[FAIL] Falta DIR para --output.\n' >&2; exit 2; }
      output_dir="$2"
      shift 2
      ;;
    --step-timeout)
      [[ $# -ge 2 ]] || { printf '[FAIL] Falta SEG para --step-timeout.\n' >&2; exit 2; }
      step_timeout_s="$2"
      shift 2
      ;;
    --pytest-timeout)
      [[ $# -ge 2 ]] || { printf '[FAIL] Falta SEG para --pytest-timeout.\n' >&2; exit 2; }
      pytest_timeout_s="$2"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      printf '[FAIL] Opcion no soportada: %s\n' "$1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

require_positive_integer "TFG_SIM_RELEASE_STEP_TIMEOUT" "$step_timeout_s"
require_positive_integer "TFG_SIM_RELEASE_PYTEST_TIMEOUT" "$pytest_timeout_s"
require_positive_integer "TFG_SIM_RELEASE_HEARTBEAT_SECONDS" "$heartbeat_s"
[[ "$owned_ports" =~ ^[0-9]+(,[0-9]+)*$ ]] || {
  printf '[FAIL] TFG_SIM_RELEASE_OWNED_PORTS debe ser una lista CSV de puertos.\n' >&2
  exit 2
}
owned_port_regex="${owned_ports//,/|}"

print_plan() {
  cat <<EOF
git_diff_check
audit_docs_links
audit_public_repo
audit_repository_structure
docker_compose_config
doctor_ubuntu_host
doctor_ubuntu_accelerated_host
doctor_ros_graphics
doctor_ubuntu_robotics_tools
pytest_full
validate_hri_offline_release
smoke_voice_local_roundtrip
smoke_semantic_local_model_live
smoke_perception_inventory
audit_perception_inventory_contract
pytest_perception_lidar_fusion
smoke_tfg_control_center
smoke_nav2_sim_headless
smoke_nav2_sim_slam_headless
simulation_stack_start
smoke_nav2_safety_layers
smoke_voice_nav2_contract
smoke_hri_safety_invariants
smoke_hri_action_lifecycle
smoke_voice_nav2_motion
smoke_voice_nav2_action_catalog
smoke_voice_nav2_object_goals
smoke_voice_nav2_stress
simulation_stack_stop
validate_lab_discovery_release
EOF
  if [[ "$include_graphical" == "true" ]]; then
    printf '%s\n' "smoke_nav2_sim_graphical"
    printf '%s\n' "smoke_tfg_control_center_graphical"
  fi
  printf '%s\n' "final_zero_residuals"
}

if [[ "$plan_only" == "true" ]]; then
  print_plan
  exit 0
fi

if [[ ! -x "$python_bin" ]]; then
  python_bin="$(command -v python3 || true)"
fi
[[ -n "$python_bin" && -x "$python_bin" ]] || {
  printf '[FAIL] Python no disponible para generar evidencia.\n' >&2
  exit 2
}

timestamp="$(date -u +%Y%m%d-%H%M%S)"
if [[ -z "$output_dir" ]]; then
  output_dir="$repo_root/var/simulation_release/$timestamp"
fi
if [[ -e "$output_dir" ]]; then
  printf '[FAIL] El directorio de evidencia ya existe: %s\n' "$output_dir" >&2
  exit 2
fi
mkdir -p "$output_dir/logs"
records_tsv="$output_dir/checks.tsv"
: >"$records_tsv"
overall_status="PASS"
finalized="false"
cleanup_recorded="false"
runtime_touched="false"
runtime_process_pattern='gzserver|gzclient|gazebo|rviz2|ros2[[:space:]]+(launch|run)|run_voice_nav2_demo|voice_nav2_sim_demo|voice_orchestrator|voice_gateway|control_center|perception_bridge|turtlebot_hri_adapter|collision_monitor|bt_navigator|controller_server|planner_server|behavior_server|waypoint_follower|lifecycle_manager'
baseline_containers="$output_dir/baseline_containers.txt"

log() {
  printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"
}

record_check() {
  local name="$1"
  local status="$2"
  local duration_s="$3"
  local log_path="$4"
  printf '%s\t%s\t%s\t%s\n' "$name" "$status" "$duration_s" "$log_path" >>"$records_tsv"
  if [[ "$status" != "PASS" ]]; then
    overall_status="FAIL"
  fi
}

residual_processes() {
  pgrep -af "$runtime_process_pattern" || true
}

residual_ports() {
  ss -H -ltnp 2>/dev/null | grep -E ":(${owned_port_regex})[[:space:]]" || true
}

residual_containers() {
  if command -v docker >/dev/null 2>&1; then
    {
      docker compose -f "$repo_root/compose/compose.yaml" \
        ps --status running -q 2>/dev/null || true
      if [[ -s "$baseline_containers" ]]; then
        comm -13 "$baseline_containers" <(docker ps -q 2>/dev/null | sort) || true
      fi
    } | awk 'NF' | sort -u
  fi
}

stop_owned_runtime() {
  if [[ "$runtime_touched" != "true" ]]; then
    return 0
  fi
  set +e
  curl --max-time 3 -fsS -X POST http://127.0.0.1:18110/api/control/stop >/dev/null 2>&1
  curl --max-time 3 -fsS -X POST http://127.0.0.1:18130/api/control/stop >/dev/null 2>&1
  timeout --foreground --kill-after=5s 60s "$repo_root/scripts/stop_voice_nav2_demo.sh" >/dev/null 2>&1
  set -e
  sleep 3
}

force_cleanup_after_failure() {
  [[ "$runtime_touched" == "true" ]] || return 0
  pkill -TERM -f "$runtime_process_pattern" 2>/dev/null || true
}

check_zero_residuals() {
  local process_log="$1"
  local port_log="$2"
  local container_log="$3"
  residual_processes >"$process_log"
  residual_ports >"$port_log"
  residual_containers >"$container_log"
  [[ ! -s "$process_log" && ! -s "$port_log" && ! -s "$container_log" ]]
}

finalize() {
  local original_rc=$?
  local final_rc="$original_rc"
  local cleanup_started cleanup_duration cleanup_processes cleanup_ports cleanup_containers
  local cleanup_after_processes cleanup_after_ports cleanup_after_containers report_rc
  if [[ "$finalized" == "true" ]]; then
    return
  fi
  set +e
  finalized="true"
  if (( original_rc != 0 )); then
    overall_status="FAIL"
  fi

  if [[ "$cleanup_recorded" != "true" ]]; then
    cleanup_started="$(date +%s)"
    cleanup_processes="$output_dir/logs/final_residual_processes.log"
    cleanup_ports="$output_dir/logs/final_residual_ports.log"
    cleanup_containers="$output_dir/logs/final_residual_containers.log"
    stop_owned_runtime
    if check_zero_residuals "$cleanup_processes" "$cleanup_ports" "$cleanup_containers"; then
      cleanup_duration="$(( $(date +%s) - cleanup_started ))"
      record_check "final_zero_residuals" "PASS" "$cleanup_duration" "$cleanup_processes"
    else
      cleanup_duration="$(( $(date +%s) - cleanup_started ))"
      record_check "final_zero_residuals" "FAIL" "$cleanup_duration" "$cleanup_processes"
      force_cleanup_after_failure
      sleep 3
      cleanup_after_processes="$output_dir/logs/final_residual_processes_after_force.log"
      cleanup_after_ports="$output_dir/logs/final_residual_ports_after_force.log"
      cleanup_after_containers="$output_dir/logs/final_residual_containers_after_force.log"
      if ! check_zero_residuals "$cleanup_after_processes" "$cleanup_after_ports" "$cleanup_after_containers"; then
        printf '[FAIL] Persisten residuos despues del cierre forzado.\n' >&2
      fi
    fi
    cleanup_recorded="true"
  fi

  report_rc=0
  OVERALL_STATUS="$overall_status" \
  RECORDS_TSV="$records_tsv" \
  OUTPUT_DIR="$output_dir" \
  TIMESTAMP="$timestamp" \
  GIT_COMMIT="$(git -C "$repo_root" rev-parse HEAD 2>/dev/null || true)" \
  GIT_BRANCH="$(git -C "$repo_root" branch --show-current 2>/dev/null || true)" \
  INCLUDE_GRAPHICAL="$include_graphical" \
  "$python_bin" - <<'PY' || report_rc=$?
from __future__ import annotations

import json
import os
from pathlib import Path


rows = []
for line in Path(os.environ["RECORDS_TSV"]).read_text(encoding="utf-8").splitlines():
    if not line:
        continue
    name, status, duration_s, log_path = line.split("\t", 3)
    rows.append(
        {
            "name": name,
            "status": status,
            "duration_s": int(duration_s),
            "log": log_path,
        }
    )

report = {
    "schema": "tfg.simulation-release.v1",
    "status": os.environ["OVERALL_STATUS"],
    "timestamp": os.environ["TIMESTAMP"],
    "scope": "ubuntu_native_simulation_no_physical_robot",
    "git": {
        "branch": os.environ["GIT_BRANCH"],
        "commit": os.environ["GIT_COMMIT"],
    },
    "graphical_required": os.environ["INCLUDE_GRAPHICAL"] == "true",
    "checks": rows,
}
output = Path(os.environ["OUTPUT_DIR"])
(output / "summary.json").write_text(
    json.dumps(report, indent=2, ensure_ascii=True) + "\n",
    encoding="utf-8",
)
lines = [
    "# TFG simulation release",
    "",
    f"- Status: **{report['status']}**",
    f"- Scope: `{report['scope']}`",
    f"- Commit: `{report['git']['commit']}`",
    f"- Graphical required: `{str(report['graphical_required']).lower()}`",
    "",
    "## Checks",
    "",
]
lines.extend(
    f"- [{item['status']}] `{item['name']}` ({item['duration_s']}s): `{item['log']}`"
    for item in rows
)
(output / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
latest = output.parent / "latest.json"
latest.write_text(json.dumps(report, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
PY
  if (( report_rc != 0 )); then
    overall_status="FAIL"
    final_rc=1
    printf '[FAIL] No se pudo generar la evidencia final (exit=%s).\n' "$report_rc" >&2
  else
    rm -f "$records_tsv"
  fi
  printf '\n[%s] Evidencia de simulacion: %s\n' "$overall_status" "$output_dir"
  if [[ "$overall_status" != "PASS" ]]; then
    final_rc=1
  fi
  trap - EXIT
  exit "$final_rc"
}
trap finalize EXIT

run_step() {
  local name="$1"
  local timeout_s="$2"
  shift 2
  local started duration_s rc runner_pid last_line next_heartbeat
  local log_path="$output_dir/logs/${name}.log"
  started="$(date +%s)"
  log "INICIO: $name (timeout=${timeout_s}s)"
  set +e
  timeout --foreground --signal=TERM --kill-after=20s "$timeout_s" "$@" >"$log_path" 2>&1 &
  runner_pid=$!
  next_heartbeat=$((SECONDS + heartbeat_s))
  while kill -0 "$runner_pid" >/dev/null 2>&1; do
    sleep 1
    if kill -0 "$runner_pid" >/dev/null 2>&1 && (( SECONDS >= next_heartbeat )); then
      last_line="$(tail -n 1 "$log_path" 2>/dev/null || true)"
      log "PROGRESO: $name sigue activo ($(( $(date +%s) - started ))s)"
      [[ -z "$last_line" ]] || printf '  ultimo: %s\n' "$last_line"
      next_heartbeat=$((SECONDS + heartbeat_s))
    fi
  done
  wait "$runner_pid"
  rc=$?
  set -e
  duration_s="$(( $(date +%s) - started ))"
  if (( rc == 0 )); then
    record_check "$name" "PASS" "$duration_s" "$log_path"
    log "[PASS] $name (${duration_s}s)"
    return 0
  fi
  record_check "$name" "FAIL" "$duration_s" "$log_path"
  log "[FAIL] $name (${duration_s}s, exit=${rc})"
  tail -n 120 "$log_path" >&2 || true
  return "$rc"
}

run_zero_residual_check() {
  local name="$1"
  local cleanup_first="${2:-true}"
  local started process_log port_log container_log duration_s
  local after_process_log after_port_log after_container_log
  started="$(date +%s)"
  process_log="$output_dir/logs/${name}_processes.log"
  port_log="$output_dir/logs/${name}_ports.log"
  container_log="$output_dir/logs/${name}_containers.log"
  if [[ "$cleanup_first" == "true" ]]; then
    stop_owned_runtime
  fi
  duration_s="$(( $(date +%s) - started ))"
  if check_zero_residuals "$process_log" "$port_log" "$container_log"; then
    record_check "$name" "PASS" "$duration_s" "$process_log"
    log "[PASS] $name (${duration_s}s)"
    return 0
  fi
  record_check "$name" "FAIL" "$duration_s" "$process_log"
  log "[FAIL] $name: procesos o puertos residuales"
  cat "$process_log" "$port_log" "$container_log" >&2 || true
  force_cleanup_after_failure
  sleep 3
  after_process_log="$output_dir/logs/${name}_processes_after_force.log"
  after_port_log="$output_dir/logs/${name}_ports_after_force.log"
  after_container_log="$output_dir/logs/${name}_containers_after_force.log"
  if ! check_zero_residuals "$after_process_log" "$after_port_log" "$after_container_log"; then
    log "[FAIL] $name: persisten residuos despues del cierre forzado"
    cat "$after_process_log" "$after_port_log" "$after_container_log" >&2 || true
  fi
  return 1
}

cd "$repo_root"

for required in bash curl docker git jq pgrep ss timeout; do
  command -v "$required" >/dev/null 2>&1 || {
    printf '[FAIL] Comando requerido no disponible: %s\n' "$required" >&2
    exit 2
  }
done

if [[ -n "$(git status --porcelain)" ]]; then
  printf '[FAIL] El release de simulacion exige un worktree limpio.\n' >&2
  exit 2
fi

if [[ -f "$HOME/.config/tfg/ros_lab.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$HOME/.config/tfg/ros_lab.env"
  set +a
fi
export ROS_DOMAIN_ID="${TFG_SIM_ROS_DOMAIN_ID:-42}"
export RMW_IMPLEMENTATION="${RMW_IMPLEMENTATION:-rmw_cyclonedds_cpp}"
export TFG_TARGET_MODE="SIMULATION"
export TFG_SIM_ROS_LOCALHOST_ONLY="1"
export ROS_LOCALHOST_ONLY="1"
export TFG_GO2_REAL_MOTION_ENABLE="0"
export TFG_GO2_REAL_NAV_ENABLE="0"
export TFG_GO2_REAL_ARM_ENABLE="0"

if [[ "$include_graphical" == "true" ]]; then
  [[ -n "${DISPLAY:-}" || -n "${WAYLAND_DISPLAY:-}" ]] || {
    printf '[FAIL] El release final requiere DISPLAY o WAYLAND_DISPLAY. Usa --headless-only solo para prevalidacion.\n' >&2
    exit 2
  }
  export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
  [[ -d "$XDG_RUNTIME_DIR" ]] || {
    printf '[FAIL] XDG_RUNTIME_DIR no existe: %s\n' "$XDG_RUNTIME_DIR" >&2
    exit 2
  }
fi

docker ps -q 2>/dev/null | sort >"$baseline_containers"
run_zero_residual_check "initial_zero_residuals" "false"
# From this point onward the release gate owns every stack process created in
# the clean environment, including one left behind by a failing test or smoke.
runtime_touched="true"
run_step "git_diff_check" 120 git diff --check
run_step "audit_docs_links" 300 "$repo_root/scripts/audit_docs_links.sh"
run_step "audit_public_repo" 300 "$repo_root/scripts/audit_public_repo.sh"
run_step "audit_repository_structure" 300 \
  "$repo_root/scripts/audit_repository_structure.sh"
run_step "docker_compose_config" 300 \
  docker compose -f "$repo_root/compose/compose.yaml" config --quiet
run_step "doctor_ubuntu_host" 300 "$repo_root/scripts/doctor_ubuntu_host.sh"
run_step "doctor_ubuntu_accelerated_host" 300 \
  "$repo_root/scripts/doctor_ubuntu_accelerated_host.sh"
run_step "doctor_ros_graphics" 300 "$repo_root/scripts/doctor_ros_graphics.sh"
run_step "doctor_ubuntu_robotics_tools" 300 "$repo_root/scripts/doctor_ubuntu_robotics_tools.sh"
run_step "pytest_full" "$pytest_timeout_s" "$python_bin" -m pytest -q --maxfail=1 --durations=25
run_step "validate_hri_offline_release" "$step_timeout_s" "$repo_root/scripts/validate_hri_offline_release.sh"
run_step "smoke_voice_local_roundtrip" 900 "$repo_root/scripts/smoke_voice_local_roundtrip.sh"
run_step "smoke_semantic_local_model_live" 900 \
  "$repo_root/scripts/smoke_semantic_local_model_live.sh"
run_step "smoke_perception_inventory" 300 \
  "$repo_root/scripts/smoke_perception_inventory.sh"
run_step "audit_perception_inventory_contract" 300 \
  "$repo_root/scripts/audit_perception_inventory_contract.sh" \
  --generate-lab-discovery --seed 42 --min-objects 8 --max-objects 8
run_step "pytest_perception_lidar_fusion" 300 "$python_bin" -m pytest -q \
  tests/test_perception_lidar_fusion.py tests/test_perception_bridge_contracts.py
run_step "smoke_tfg_control_center" "$step_timeout_s" "$repo_root/scripts/smoke_tfg_control_center.sh"
run_zero_residual_check "headless_control_center_cleanup"

run_step "smoke_nav2_sim_headless" "$step_timeout_s" \
  "$repo_root/scripts/smoke_nav2_sim.sh" --headless --no-slam --timeout 45
run_zero_residual_check "nav2_headless_cleanup"
run_step "smoke_nav2_sim_slam_headless" "$step_timeout_s" \
  "$repo_root/scripts/smoke_nav2_sim.sh" --headless --slam --timeout 45
run_zero_residual_check "nav2_slam_cleanup"

run_step "simulation_stack_start" "$step_timeout_s" \
  "$repo_root/scripts/run_voice_nav2_demo.sh" \
  --backend mock --scenario lab_semantic --headless --no-browser --force-clean
run_step "smoke_nav2_safety_layers" "$step_timeout_s" "$repo_root/scripts/smoke_nav2_safety_layers.sh"
run_step "smoke_voice_nav2_contract" "$step_timeout_s" "$repo_root/scripts/smoke_voice_nav2_contract.sh"
run_step "smoke_hri_safety_invariants" "$step_timeout_s" "$repo_root/scripts/smoke_hri_safety_invariants.sh"
run_step "smoke_hri_action_lifecycle" "$step_timeout_s" \
  "$repo_root/scripts/smoke_hri_action_lifecycle.sh" "robot, ve a la estacion de carga"
run_step "smoke_voice_nav2_motion" "$step_timeout_s" \
  "$repo_root/scripts/smoke_voice_nav2_motion.sh"
run_step "smoke_voice_nav2_action_catalog" "$step_timeout_s" \
  "$repo_root/scripts/smoke_voice_nav2_action_catalog.sh"
run_step "smoke_voice_nav2_object_goals" "$step_timeout_s" \
  "$repo_root/scripts/smoke_voice_nav2_object_goals.sh"
run_step "smoke_voice_nav2_stress" "$step_timeout_s" \
  "$repo_root/scripts/smoke_voice_nav2_stress.sh"
run_step "simulation_stack_stop" 120 "$repo_root/scripts/stop_voice_nav2_demo.sh"
run_zero_residual_check "safety_stack_cleanup"

run_step "validate_lab_discovery_release" "$step_timeout_s" \
  env TFG_DISCOVERY_SEED=42 TFG_DISCOVERY_MIN_OBJECTS=8 \
  TFG_DISCOVERY_MAX_OBJECTS=8 TFG_DISCOVERY_SMOKE_ROS_DOMAIN_ID=42 \
  "$repo_root/scripts/validate_lab_discovery_release.sh"
run_zero_residual_check "lab_discovery_cleanup"

if [[ "$include_graphical" == "true" ]]; then
  run_step "smoke_nav2_sim_graphical" "$step_timeout_s" \
    "$repo_root/scripts/smoke_nav2_sim.sh" --gui --no-slam --timeout 45
  run_zero_residual_check "graphical_nav2_cleanup"
  run_step "smoke_tfg_control_center_graphical" "$step_timeout_s" \
    "$repo_root/scripts/smoke_tfg_control_center_graphical.sh"
  run_zero_residual_check "graphical_control_center_cleanup"
fi

cleanup_recorded="true"
run_zero_residual_check "final_zero_residuals"
log "Release de simulacion validado."
