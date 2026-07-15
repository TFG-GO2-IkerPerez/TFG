#!/usr/bin/env bash
set -Eeuo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
python_bin="${PYTHON:-${repo_root}/.venv/bin/python}"
include_graphical="true"
plan_only="false"
ros_offline_only="false"
step_timeout_s="${TFG_SIM_RELEASE_STEP_TIMEOUT:-1800}"
pytest_timeout_s="${TFG_SIM_RELEASE_PYTEST_TIMEOUT:-900}"
heartbeat_s="${TFG_SIM_RELEASE_HEARTBEAT_SECONDS:-20}"
output_dir=""
owned_ports="${TFG_SIM_RELEASE_OWNED_PORTS:-8000,8010,18110,18130}"

base_required_checks=(
  initial_zero_residuals
  git_diff_check
  audit_docs_links
  audit_public_repo
  audit_repository_structure
  docker_compose_config
  doctor_ubuntu_host
  doctor_ubuntu_accelerated_host
  doctor_ros_graphics
  doctor_ubuntu_robotics_tools
  ros_offline_workspace_bridge
  pytest_full
  validate_hri_offline_release
  smoke_voice_local_roundtrip
  smoke_semantic_local_model_live
  smoke_perception_inventory
  audit_perception_inventory_contract
  pytest_perception_lidar_fusion
  smoke_tfg_control_center
  headless_control_center_cleanup
  smoke_nav2_sim_headless
  nav2_headless_cleanup
  smoke_nav2_sim_slam_headless
  nav2_slam_cleanup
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
  safety_stack_cleanup
  validate_lab_discovery_release
  lab_discovery_cleanup
)

usage() {
  cat <<EOF
Uso:
  ./scripts/validate_simulation_release.sh [opciones]

Opciones:
  --headless-only       Omite exclusivamente el smoke grafico Gazebo/RViz2.
  --ros-offline-only    Valida workspace ROS y bridge en modo local sin ejecutar el release completo.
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
    --ros-offline-only)
      ros_offline_only="true"
      include_graphical="false"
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
  if [[ "$ros_offline_only" == "true" ]]; then
    printf '%s\n' "ros_offline_workspace_bridge"
    printf '%s\n' "final_zero_residuals"
    return
  fi
  printf '%s\n' "${base_required_checks[@]}"
  if [[ "$include_graphical" == "true" ]]; then
    printf '%s\n' "smoke_nav2_sim_graphical"
    printf '%s\n' "graphical_nav2_cleanup"
    printf '%s\n' "smoke_tfg_control_center_graphical"
    printf '%s\n' "graphical_control_center_cleanup"
  fi
  printf '%s\n' "final_repository_state"
  printf '%s\n' "final_zero_residuals"
}

if [[ "$plan_only" == "true" ]]; then
  print_plan
  exit 0
fi

mapfile -t required_checks < <(print_plan)

if [[ ! -x "$python_bin" ]]; then
  python_bin="$(command -v python3 || true)"
fi
[[ -n "$python_bin" && -x "$python_bin" ]] || {
  printf '[FAIL] Python no disponible para generar evidencia.\n' >&2
  exit 2
}

timestamp="$(date -u +%Y%m%d-%H%M%S)"
started_epoch="$(date +%s)"
started_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
git_commit_current="$(git -C "$repo_root" rev-parse HEAD 2>/dev/null || true)"
git_branch_current="$(git -C "$repo_root" branch --show-current 2>/dev/null || true)"
git_commit_final=""
git_branch_final=""
clean_at_end="false"
git_state_final_valid="false"
if [[ -z "$output_dir" ]]; then
  output_dir="$repo_root/var/simulation_release/$timestamp"
fi
if [[ -e "$output_dir" ]]; then
  printf '[FAIL] El directorio de evidencia ya existe: %s\n' "$output_dir" >&2
  exit 2
fi
mkdir -p "$output_dir/logs"
records_tsv="$output_dir/checks.tsv"
required_checks_file="$output_dir/required_checks.txt"
: >"$records_tsv"
printf '%s\n' "${required_checks[@]}" >"$required_checks_file"
overall_status="PASS"
finalized="false"
cleanup_recorded="false"
runtime_touched="false"
execution_complete="false"
termination_signal=""
active_step=""
active_started="0"
active_log_path=""
active_runner_pid=""
runtime_process_pattern='gzserver|gzclient|gazebo|rviz2|ros2[[:space:]]+(launch|run)|run_voice_nav2_demo|voice_nav2_sim_demo|voice_orchestrator|voice_gateway|control_center|perception_bridge|turtlebot_hri_adapter|collision_monitor|bt_navigator|controller_server|planner_server|behavior_server|waypoint_follower|lifecycle_manager|go2_bridge\.command_bridge|run_go2_command_bridge|go2_command_bridge'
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

result_recorded() {
  local name="$1"
  awk -F '\t' -v expected="$name" '$1 == expected { found = 1 } END { exit !found }' "$records_tsv"
}

publish_incomplete_marker() {
  OUTPUT_DIR="$output_dir" \
  REQUIRED_CHECKS_FILE="$required_checks_file" \
  TIMESTAMP="$timestamp" \
  STARTED_AT="$started_at" \
  GIT_COMMIT="$git_commit_current" \
  GIT_BRANCH="$git_branch_current" \
  INCLUDE_GRAPHICAL="$include_graphical" \
  "$python_bin" - <<'PY'
from __future__ import annotations

import json
import os
from pathlib import Path


def atomic_write(path: Path, content: str) -> None:
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(content, encoding="utf-8")
    temporary.replace(path)


output = Path(os.environ["OUTPUT_DIR"])
required = Path(os.environ["REQUIRED_CHECKS_FILE"]).read_text(
    encoding="utf-8"
).splitlines()
report = {
    "schema": "tfg.simulation-release.v2",
    "status": "INCOMPLETE",
    "complete": False,
    "timestamp": os.environ["TIMESTAMP"],
    "recorded_at": os.environ["STARTED_AT"],
    "git": {
        "branch": os.environ["GIT_BRANCH"],
        "commit": os.environ["GIT_COMMIT"],
        "final_branch": None,
        "final_commit": None,
        "clean_at_end": False,
    },
    "scope": "ubuntu_native_simulation_no_physical_robot",
    "graphical_required": os.environ["INCLUDE_GRAPHICAL"] == "true",
    "required_checks": required,
    "required_results": [
        {"name": name, "status": "MISSING"} for name in required
    ],
    "checks": [],
    "freshness": {"age_seconds": 0, "max_age_seconds": 300, "is_fresh": False},
    "integrity": {
        "required_order_valid": False,
        "missing_checks": required,
        "duplicate_checks": [],
        "unexpected_checks": [],
        "non_pass_checks": required,
        "git_commit_present": False,
        "git_state_final_valid": False,
        "timestamps_fresh": False,
    },
}
payload = json.dumps(report, indent=2, ensure_ascii=True) + "\n"
atomic_write(output / "summary.json", payload)
atomic_write(output.parent / "latest.json", payload)
PY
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
  terminate_runtime_processes_excluding_ancestors
}

is_current_process_or_ancestor() {
  local candidate_pid="$1"
  local cursor_pid="$$"
  while [[ "$cursor_pid" =~ ^[0-9]+$ && "$cursor_pid" -gt 1 ]]; do
    [[ "$candidate_pid" == "$cursor_pid" ]] && return 0
    cursor_pid="$(ps -o ppid= -p "$cursor_pid" 2>/dev/null | tr -d '[:space:]')"
  done
  return 1
}

terminate_runtime_processes_excluding_ancestors() {
  local candidate_pid candidate_command
  while IFS= read -r candidate_pid; do
    [[ "$candidate_pid" =~ ^[0-9]+$ ]] || continue
    if is_current_process_or_ancestor "$candidate_pid"; then
      log "Limpieza forzada: se excluye PID protegido $candidate_pid."
      continue
    fi
    candidate_command="$(ps -o args= -p "$candidate_pid" 2>/dev/null || true)"
    [[ -n "$candidate_command" ]] || continue
    log "Limpieza forzada: TERM PID $candidate_pid ($candidate_command)"
    kill -TERM "$candidate_pid" 2>/dev/null || true
  done < <(pgrep -f "$runtime_process_pattern" || true)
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

capture_final_repository_state() {
  git_commit_final="$(git -C "$repo_root" rev-parse HEAD 2>/dev/null || true)"
  git_branch_final="$(git -C "$repo_root" branch --show-current 2>/dev/null || true)"
  if [[ -z "$(git -C "$repo_root" status --porcelain --untracked-files=all 2>/dev/null)" ]]; then
    clean_at_end="true"
  else
    clean_at_end="false"
  fi
  if [[ "$git_commit_final" == "$git_commit_current" && \
    "$git_branch_final" == "$git_branch_current" && \
    "$clean_at_end" == "true" ]]; then
    git_state_final_valid="true"
  else
    git_state_final_valid="false"
  fi
}

run_final_repository_state_check() {
  local final_commit final_branch final_clean
  final_commit="$(git -C "$repo_root" rev-parse HEAD 2>/dev/null || true)"
  final_branch="$(git -C "$repo_root" branch --show-current 2>/dev/null || true)"
  final_clean="false"
  if [[ -z "$(git -C "$repo_root" status --porcelain --untracked-files=all 2>/dev/null)" ]]; then
    final_clean="true"
  fi
  [[ "$final_commit" == "$git_commit_current" ]] || {
    printf '[FAIL] HEAD cambio durante el release: inicio=%s final=%s\n' \
      "$git_commit_current" "$final_commit" >&2
    return 1
  }
  [[ "$final_branch" == "$git_branch_current" ]] || {
    printf '[FAIL] La rama cambio durante el release: inicio=%s final=%s\n' \
      "$git_branch_current" "$final_branch" >&2
    return 1
  }
  [[ "$final_clean" == "true" ]] || {
    printf '[FAIL] El worktree termino con cambios.\n' >&2
    git -C "$repo_root" status --short >&2 || true
    return 1
  }
}

finalize() {
  local original_rc=$?
  local final_rc="$original_rc"
  local cleanup_started cleanup_duration cleanup_processes cleanup_ports cleanup_containers
  local cleanup_after_processes cleanup_after_ports cleanup_after_containers report_rc
  local interrupted_duration=0
  local finished_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  local finished_epoch="$(date +%s)"
  if [[ "$finalized" == "true" ]]; then
    return
  fi
  set +e
  finalized="true"
  if [[ -n "$active_runner_pid" ]] && kill -0 "$active_runner_pid" >/dev/null 2>&1; then
    kill -TERM "$active_runner_pid" >/dev/null 2>&1 || true
    wait "$active_runner_pid" >/dev/null 2>&1 || true
  fi
  if [[ -n "$active_step" ]] && ! result_recorded "$active_step"; then
    interrupted_duration="$(( $(date +%s) - active_started ))"
    record_check "$active_step" "INTERRUPTED" "$interrupted_duration" "$active_log_path"
  fi
  if (( original_rc != 0 )); then
    overall_status="FAIL"
  fi

  capture_final_repository_state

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
  EXECUTION_COMPLETE="$execution_complete" \
  TERMINATION_SIGNAL="$termination_signal" \
  RECORDS_TSV="$records_tsv" \
  REQUIRED_CHECKS_FILE="$required_checks_file" \
  OUTPUT_DIR="$output_dir" \
  TIMESTAMP="$timestamp" \
  STARTED_AT="$started_at" \
  STARTED_EPOCH="$started_epoch" \
  FINISHED_AT="$finished_at" \
  FINISHED_EPOCH="$finished_epoch" \
  GIT_COMMIT="$git_commit_current" \
  GIT_BRANCH="$git_branch_current" \
  GIT_FINAL_COMMIT="$git_commit_final" \
  GIT_FINAL_BRANCH="$git_branch_final" \
  CLEAN_AT_END="$clean_at_end" \
  GIT_STATE_FINAL_VALID="$git_state_final_valid" \
  INCLUDE_GRAPHICAL="$include_graphical" \
  "$python_bin" - <<'PY' || report_rc=$?
from __future__ import annotations

from collections import Counter
import hashlib
import json
import os
import re
import time
from pathlib import Path


def atomic_write(path: Path, content: str) -> None:
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(content, encoding="utf-8")
    temporary.replace(path)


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

required = Path(os.environ["REQUIRED_CHECKS_FILE"]).read_text(
    encoding="utf-8"
).splitlines()
names = [row["name"] for row in rows]
counts = Counter(names)
missing = [name for name in required if counts[name] == 0]
duplicates = [name for name, count in counts.items() if count > 1]
unexpected = [name for name in names if name not in required]
non_pass = [row["name"] for row in rows if row["status"] != "PASS"]
complete = os.environ["EXECUTION_COMPLETE"] == "true"
termination_signal = os.environ["TERMINATION_SIGNAL"]
order_valid = names == required
git_commit = os.environ["GIT_COMMIT"]
git_commit_present = bool(re.fullmatch(r"[0-9a-f]{40}", git_commit))
git_final_commit = os.environ["GIT_FINAL_COMMIT"]
git_final_branch = os.environ["GIT_FINAL_BRANCH"]
clean_at_end = os.environ["CLEAN_AT_END"] == "true"
git_state_final_valid = os.environ["GIT_STATE_FINAL_VALID"] == "true"
finished_epoch = int(os.environ["FINISHED_EPOCH"])
evidence_age_seconds = max(0, int(time.time()) - finished_epoch)
timestamps_fresh = (
    bool(os.environ["STARTED_AT"])
    and bool(os.environ["FINISHED_AT"])
    and int(os.environ["STARTED_EPOCH"]) <= finished_epoch
    and evidence_age_seconds <= 300
)
required_results = []
for name in required:
    matching = [row["status"] for row in rows if row["name"] == name]
    required_results.append(
        {
            "name": name,
            "status": matching[0] if len(matching) == 1 else ("MISSING" if not matching else "DUPLICATE"),
        }
    )
output = Path(os.environ["OUTPUT_DIR"])
graphical_required = os.environ["INCLUDE_GRAPHICAL"] == "true"
graphical_evidence_link = output / "graphical_evidence.json"


def artifact_matches(item: object) -> bool:
    if not isinstance(item, dict):
        return False
    path_value = item.get("path")
    expected_size = item.get("size_bytes")
    expected_sha256 = item.get("sha256")
    if not isinstance(path_value, str) or not isinstance(expected_size, int):
        return False
    if not isinstance(expected_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_sha256):
        return False
    path = Path(path_value)
    if not path.is_file() or path.stat().st_size != expected_size:
        return False
    return hashlib.sha256(path.read_bytes()).hexdigest() == expected_sha256


graphical_evidence: dict[str, object] = {
    "available": False,
    "link": str(graphical_evidence_link),
}
graphical_evidence_valid = not graphical_required
if graphical_required and graphical_evidence_link.is_file():
    try:
        manifest = json.loads(graphical_evidence_link.read_text(encoding="utf-8"))
        graphical_evidence = {
            "available": True,
            "link": str(graphical_evidence_link),
            "stable_manifest": manifest.get("stable_manifest"),
            "artifacts": {
                key: manifest.get(key)
                for key in ("summary", "visual_render_png", "visual_render_pixels")
            },
        }
        graphical_evidence_valid = (
            manifest.get("schema") == "tfg.control-center-graphical-evidence.v1"
            and manifest.get("status") == "PASS"
            and manifest.get("complete") is True
            and all(
                artifact_matches(manifest.get(key))
                for key in ("summary", "visual_render_png", "visual_render_pixels")
            )
        )
    except (OSError, ValueError, TypeError):
        graphical_evidence_valid = False
integrity_ok = (
    os.environ["OVERALL_STATUS"] == "PASS"
    and complete
    and not termination_signal
    and not missing
    and not duplicates
    and not unexpected
    and not non_pass
    and order_valid
    and git_commit_present
    and git_state_final_valid
    and graphical_evidence_valid
    and timestamps_fresh
)
report = {
    "schema": "tfg.simulation-release.v2",
    "status": "PASS" if integrity_ok else "FAIL",
    "complete": complete and integrity_ok,
    "timestamp": os.environ["TIMESTAMP"],
    "recorded_at": os.environ["FINISHED_AT"],
    "started_at": os.environ["STARTED_AT"],
    "scope": "ubuntu_native_simulation_no_physical_robot",
    "git": {
        "branch": os.environ["GIT_BRANCH"],
        "commit": os.environ["GIT_COMMIT"],
        "final_branch": git_final_branch,
        "final_commit": git_final_commit,
        "clean_at_end": clean_at_end,
    },
    "freshness": {
        "age_seconds": evidence_age_seconds,
        "max_age_seconds": 300,
        "is_fresh": timestamps_fresh,
    },
    "graphical_required": graphical_required,
    "graphical_evidence": graphical_evidence,
    "termination_signal": termination_signal or None,
    "required_checks": required,
    "required_results": required_results,
    "checks": rows,
    "integrity": {
        "required_order_valid": order_valid,
        "missing_checks": missing,
        "duplicate_checks": duplicates,
        "unexpected_checks": unexpected,
        "non_pass_checks": non_pass,
        "git_commit_present": git_commit_present,
        "git_state_final_valid": git_state_final_valid,
        "graphical_evidence_valid": graphical_evidence_valid,
        "timestamps_fresh": timestamps_fresh,
    },
}
json_payload = json.dumps(report, indent=2, ensure_ascii=True) + "\n"
lines = [
    "# TFG simulation release",
    "",
    f"- Status: **{report['status']}**",
    f"- Scope: `{report['scope']}`",
    f"- Commit: `{report['git']['commit']}`",
    f"- Final commit: `{report['git']['final_commit']}`",
    f"- Worktree clean at end: `{str(report['git']['clean_at_end']).lower()}`",
    f"- Graphical required: `{str(report['graphical_required']).lower()}`",
    f"- Graphical evidence: `{report['graphical_evidence']['link']}`",
    f"- Complete: `{str(report['complete']).lower()}`",
    "",
    "## Checks",
    "",
]
lines.extend(
    f"- [{item['status']}] `{item['name']}`"
    for item in required_results
)
atomic_write(output / "summary.json", json_payload)
atomic_write(output / "summary.md", "\n".join(lines) + "\n")
atomic_write(output.parent / "latest.json", json_payload)
(output / ".final_status").write_text(report["status"] + "\n", encoding="ascii")
PY
  if (( report_rc != 0 )); then
    overall_status="FAIL"
    final_rc=1
    printf '[FAIL] No se pudo generar la evidencia final (exit=%s).\n' "$report_rc" >&2
  else
    rm -f "$records_tsv"
    if [[ -f "$output_dir/.final_status" ]]; then
      overall_status="$(<"$output_dir/.final_status")"
      rm -f "$output_dir/.final_status"
    else
      overall_status="FAIL"
      final_rc=1
    fi
  fi
  printf '\n[%s] Evidencia de simulacion: %s\n' "$overall_status" "$output_dir"
  if [[ "$overall_status" != "PASS" ]]; then
    final_rc=1
  fi
  trap - EXIT
  exit "$final_rc"
}
trap finalize EXIT

handle_termination() {
  local signal_name="$1"
  local exit_code="$2"
  termination_signal="$signal_name"
  overall_status="FAIL"
  if [[ -n "$active_runner_pid" ]] && kill -0 "$active_runner_pid" >/dev/null 2>&1; then
    kill -TERM "$active_runner_pid" >/dev/null 2>&1 || true
  fi
  exit "$exit_code"
}

trap 'handle_termination HUP 129' HUP
trap 'handle_termination INT 130' INT
trap 'handle_termination TERM 143' TERM

publish_incomplete_marker

run_step() {
  local name="$1"
  local timeout_s="$2"
  shift 2
  local started duration_s rc runner_pid last_line next_heartbeat
  local log_path="$output_dir/logs/${name}.log"
  started="$(date +%s)"
  active_step="$name"
  active_started="$started"
  active_log_path="$log_path"
  log "INICIO: $name (timeout=${timeout_s}s)"
  set +e
  if declare -F "$1" >/dev/null 2>&1; then
    local function_name="$1"
    export repo_root output_dir git_commit_current git_branch_current
    export -f "$function_name"
    timeout --foreground --signal=TERM --kill-after=20s "$timeout_s" \
      bash -Eeuo pipefail -c "$function_name" >"$log_path" 2>&1 &
  else
    timeout --foreground --signal=TERM --kill-after=20s "$timeout_s" "$@" >"$log_path" 2>&1 &
  fi
  runner_pid=$!
  active_runner_pid="$runner_pid"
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
  active_runner_pid=""
  set -e
  duration_s="$(( $(date +%s) - started ))"
  if (( rc == 0 )); then
    record_check "$name" "PASS" "$duration_s" "$log_path"
    active_step=""
    log "[PASS] $name (${duration_s}s)"
    return 0
  fi
  if (( rc == 124 || rc == 137 )); then
    record_check "$name" "TIMEOUT" "$duration_s" "$log_path"
  elif (( rc >= 128 )); then
    record_check "$name" "TERMINATED" "$duration_s" "$log_path"
  else
    record_check "$name" "FAIL" "$duration_s" "$log_path"
  fi
  active_step=""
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
  active_step="$name"
  active_started="$started"
  active_log_path="$process_log"
  active_runner_pid=""
  if [[ "$cleanup_first" == "true" ]]; then
    stop_owned_runtime
  fi
  duration_s="$(( $(date +%s) - started ))"
  if check_zero_residuals "$process_log" "$port_log" "$container_log"; then
    record_check "$name" "PASS" "$duration_s" "$process_log"
    active_step=""
    log "[PASS] $name (${duration_s}s)"
    return 0
  fi
  record_check "$name" "FAIL" "$duration_s" "$process_log"
  active_step=""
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

run_ros_offline_workspace_bridge_gate() {
  local ros_workspace="${TFG_ROS_WORKSPACE:-$repo_root/ros2_ws}"
  local package_listing="$output_dir/ros_offline_workspace_packages.txt"
  local package_name
  local -a required_packages=(
    go2_bridge
    go2_video_bridge
    perception_bridge
    task_manager
  )

  [[ -d "$ros_workspace" && -d "$ros_workspace/src" ]] || {
    printf '[FAIL] Workspace ROS seleccionado invalido: %s (se esperaba directorio con src).\n' \
      "$ros_workspace" >&2
    return 1
  }
  ros_workspace="$(cd "$ros_workspace" && pwd -P)"

  for required in colcon ros2 grep; do
    command -v "$required" >/dev/null 2>&1 || {
      printf '[FAIL] Herramienta ROS requerida no disponible: %s\n' "$required" >&2
      return 1
    }
  done

  export PYTHONNOUSERSITE=1
  export ROS_LOCALHOST_ONLY=1
  export TFG_SIM_ROS_LOCALHOST_ONLY=1
  export TFG_TARGET_MODE="SIMULATION"
  export TFG_GO2_REAL_MOTION_ENABLE=0
  export TFG_GO2_REAL_NAV_ENABLE=0
  export TFG_GO2_REAL_ARM_ENABLE=0
  export TFG_GO2_BRIDGE_BACKEND="dry_run"
  export TFG_GO2_BRIDGE_ARMED=0
  export TFG_GO2_ROBOT_IP=""

  # shellcheck disable=SC1091
  source "$repo_root/scripts/source_ros_env.sh"
  if ! (cd "$ros_workspace" && colcon list --names-only >"$package_listing"); then
    printf '[FAIL] No se pudo enumerar paquetes del workspace ROS: %s\n' "$ros_workspace" >&2
    return 1
  fi
  sort -o "$package_listing" "$package_listing"
  printf '[TFG] Workspace ROS offline: %s\n' "$ros_workspace"
  cat "$package_listing"

  for package_name in "${required_packages[@]}"; do
    if ! grep -Fxq "$package_name" "$package_listing"; then
      printf '[FAIL] Falta paquete ROS obligatorio en %s: %s\n' \
        "$ros_workspace" "$package_name" >&2
      return 1
    fi
  done

  (
    cd "$ros_workspace"
    colcon build --symlink-install --packages-up-to "${required_packages[@]}"
  )

  [[ -f "$ros_workspace/install/setup.bash" ]] || {
    printf '[FAIL] El build ROS no produjo install/setup.bash: %s\n' "$ros_workspace" >&2
    return 1
  }
  # shellcheck disable=SC1090
  export COLCON_TRACE="${COLCON_TRACE:-}"
  # ROS setup scripts use optional tracing variables without defaults. Keep the
  # gate strict everywhere else, but allow the vendor setup to initialize them.
  set +u
  source "$ros_workspace/install/setup.bash"
  set -u

  (
    cd "$ros_workspace"
    colcon test --packages-select "${required_packages[@]}"
    colcon test-result --verbose --all
  )

  # --show-args inspecciona contratos de launch sin iniciar nodos ni abrir red Go2.
  ros2 launch go2_bridge go2_telemetry_adapter.launch.py --show-args
  ros2 launch perception_bridge perception_bridge.launch.py --show-args

  env \
    PYTHONNOUSERSITE=1 \
    TFG_SOURCE_WORKSPACE_OVERLAY=0 \
    ROS_LOCALHOST_ONLY=1 \
    TFG_SIM_ROS_LOCALHOST_ONLY=1 \
    TFG_TARGET_MODE=SIMULATION \
    TFG_GO2_REAL_MOTION_ENABLE=0 \
    TFG_GO2_REAL_NAV_ENABLE=0 \
    TFG_GO2_REAL_ARM_ENABLE=0 \
    TFG_GO2_BRIDGE_BACKEND=dry_run \
    TFG_GO2_BRIDGE_ARMED=0 \
    TFG_GO2_ROBOT_IP="" \
    "$repo_root/scripts/smoke_go2_command_bridge.sh"
}

cd "$repo_root"

required_commands=(bash curl git jq pgrep ps ss timeout)
if [[ "$ros_offline_only" != "true" ]]; then
  required_commands+=(docker)
fi
for required in "${required_commands[@]}"; do
  command -v "$required" >/dev/null 2>&1 || {
    printf '[FAIL] Comando requerido no disponible: %s\n' "$required" >&2
    exit 2
  }
done

if [[ "$ros_offline_only" != "true" && -n "$(git status --porcelain)" ]]; then
  printf '[FAIL] El release de simulacion exige un worktree limpio.\n' >&2
  exit 2
fi

# A simulation release must never inherit the real-lab NIC or DDS profile.
# Every runtime smoke below either uses localhost discovery or writes its own
# temporary CycloneDDS configuration.
unset CYCLONEDDS_URI
unset TFG_SIM_CYCLONEDDS_URI
unset TFG_SIM_VOICE_GATEWAY_CYCLONEDDS_URI
unset VOICE_GATEWAY_CYCLONEDDS_URI
export ROS_DOMAIN_ID="${TFG_SIM_ROS_DOMAIN_ID:-42}"
export RMW_IMPLEMENTATION="${RMW_IMPLEMENTATION:-rmw_cyclonedds_cpp}"
[[ "$RMW_IMPLEMENTATION" == "rmw_cyclonedds_cpp" ]] || {
  printf '[FAIL] El release de simulacion exige RMW_IMPLEMENTATION=rmw_cyclonedds_cpp para mantener el DDS local aislado.\n' >&2
  exit 2
}
export TFG_SIM_RMW_IMPLEMENTATION="$RMW_IMPLEMENTATION"
export TFG_TARGET_MODE="SIMULATION"
export TFG_SIM_ROS_LOCALHOST_ONLY="1"
export ROS_LOCALHOST_ONLY="1"
export PYTHONNOUSERSITE=1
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

if command -v docker >/dev/null 2>&1; then
  docker ps -q 2>/dev/null | sort >"$baseline_containers"
else
  : >"$baseline_containers"
fi
if [[ "$ros_offline_only" != "true" ]]; then
  run_zero_residual_check "initial_zero_residuals" "false"
fi
if [[ "$ros_offline_only" == "true" ]]; then
  run_step "ros_offline_workspace_bridge" "$step_timeout_s" \
    run_ros_offline_workspace_bridge_gate
  cleanup_recorded="true"
  run_zero_residual_check "final_zero_residuals" "false"
  execution_complete="true"
  log "Gate ROS offline validado."
  exit 0
fi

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
run_step "ros_offline_workspace_bridge" "$step_timeout_s" \
  run_ros_offline_workspace_bridge_gate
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
  TFG_DISCOVERY_MAX_OBJECTS=8 TFG_SIM_ROS_DOMAIN_ID=42 \
  TFG_SIM_RMW_IMPLEMENTATION="$RMW_IMPLEMENTATION" \
  "$repo_root/scripts/validate_lab_discovery_release.sh"
run_zero_residual_check "lab_discovery_cleanup"

if [[ "$include_graphical" == "true" ]]; then
  run_step "smoke_nav2_sim_graphical" "$step_timeout_s" \
    "$repo_root/scripts/smoke_nav2_sim.sh" --gui --no-slam --timeout 45
  run_zero_residual_check "graphical_nav2_cleanup"
  run_step "smoke_tfg_control_center_graphical" "$step_timeout_s" \
    env TFG_GRAPHICAL_EVIDENCE_LINK_FILE="$output_dir/graphical_evidence.json" \
    "$repo_root/scripts/smoke_tfg_control_center_graphical.sh"
  run_zero_residual_check "graphical_control_center_cleanup"
fi

cleanup_recorded="true"
run_step "final_repository_state" 120 run_final_repository_state_check
run_zero_residual_check "final_zero_residuals"
execution_complete="true"
log "Release de simulacion validado."
