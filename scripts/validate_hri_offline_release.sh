#!/usr/bin/env bash
set -Eeuo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

# shellcheck source=scripts/lib/git_worktree_env.sh
source "$repo_root/scripts/lib/git_worktree_env.sh"
tfg_normalize_git_worktree_env "$repo_root"

export TFG_REPO_ROOT="$repo_root"
export VOICE_GATEWAY_TRANSCRIBER="${VOICE_GATEWAY_TRANSCRIBER:-mock}"
export VOICE_GATEWAY_USE_ROS_ORCHESTRATOR="0"
export PYTHONPATH="$repo_root/ros2_ws/src/bridges/perception_bridge:$repo_root/ros2_ws/src/apps/voice_gateway:$repo_root/ros2_ws/src/core/intent_parser:$repo_root/ros2_ws/src/core/safety_supervisor:$repo_root/ros2_ws/src/core/task_manager:$repo_root/ros2_ws/src/mocks/mock_hw:${PYTHONPATH:-}"

python_bin="${PYTHON:-$repo_root/.venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then
  python_bin="python3"
fi

command -v "$python_bin" >/dev/null 2>&1 || {
  printf '[FAIL] Python no disponible: %s\n' "$python_bin" >&2
  exit 1
}

python_has_release_deps() {
  "$1" - <<'PY'
import importlib.util
import sys

modules = {
    "fastapi": "fastapi",
    "pydantic": "pydantic",
    "pytest": "pytest",
    "yaml": "PyYAML",
}
missing = [package for module, package in modules.items() if importlib.util.find_spec(module) is None]
if missing:
    print(",".join(missing))
    raise SystemExit(1)
PY
}

ensure_python_runtime() {
  local missing
  if missing="$(python_has_release_deps "$python_bin" 2>/dev/null)"; then
    return 0
  fi
  if [[ "${TFG_RELEASE_AUTO_VENV:-1}" != "1" ]]; then
    printf '[FAIL] Python sin dependencias (%s). Define PYTHON=.venv/bin/python o habilita TFG_RELEASE_AUTO_VENV=1.\n' "$missing" >&2
    return 1
  fi
  printf '[WARN] Python sin dependencias (%s). Preparando .venv local limpio para validacion offline.\n' "$missing"
  python3 -m venv --clear "$repo_root/.venv" || {
    printf '[FAIL] No se pudo crear .venv. Instala python3-venv o define PYTHON a un entorno valido.\n' >&2
    return 1
  }
  "$repo_root/.venv/bin/python" -m ensurepip --upgrade >/dev/null
  "$repo_root/.venv/bin/python" -m pip install --upgrade pip setuptools wheel >/dev/null || {
    printf '[FAIL] No se pudo actualizar pip en .venv.\n' >&2
    return 1
  }
  "$repo_root/.venv/bin/python" -m pip install -r "$repo_root/requirements-dev.txt" >/dev/null || {
    printf '[FAIL] No se pudieron instalar dependencias desde requirements-dev.txt.\n' >&2
    return 1
  }
  python_bin="$repo_root/.venv/bin/python"
  python_has_release_deps "$python_bin" >/dev/null
}

ensure_python_runtime || exit 1

pytest_scope="${TFG_RELEASE_PYTEST_SCOPE:-fast}"
case "$pytest_scope" in
  all)
    pytest_targets=(tests)
    ;;
  fast)
    pytest_targets=(
      tests/test_intent_parser.py
      tests/test_safety_supervisor.py
      tests/test_task_manager_runtime.py
      tests/test_go2_real_adapter_contract.py
      tests/test_hri_ros_interface_contract.py
      tests/test_hri_contract_integrity.py
      tests/test_hri_dialogue_playbooks.py
      tests/test_hri_dialogue_scenarios.py
      tests/test_voice_gateway_api.py
      tests/test_motion_safety_events.py
      tests/test_go2_live_motion_safety.py
      tests/test_go2_real_motion_safety.py
      tests/test_go2_relative_move.py
      tests/test_go2_real_pipeline_integration.py
      tests/test_task_manager_ros_adapter.py
    )
    ;;
  *)
    printf '[FAIL] TFG_RELEASE_PYTEST_SCOPE debe ser fast o all: %s\n' "$pytest_scope" >&2
    exit 2
    ;;
esac

required_checks=(
  json_contracts
  git_diff_check
  pytest_fast_offline
  asr_readiness
  semantic_interpreter_contract
  hri_command_ledger_contract
  go2_bridge_contract
  semantic_local_model
  semantic_gemini_config
  gpu_watchdog
  perception_inventory_endpoint
  perception_inventory_audit
  hri_baseline
  tts_gateway
)

timestamp="$(date -u +%Y%m%d-%H%M%S)"
started_epoch="$(date +%s)"
started_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
git_commit_current="$(git -C "$repo_root" rev-parse HEAD 2>/dev/null || true)"
git_branch_current="$(git -C "$repo_root" branch --show-current 2>/dev/null || true)"
evidence_root="${TFG_HRI_RELEASE_EVIDENCE_ROOT:-$repo_root/var/hri_offline_release}"
run_dir="$evidence_root/$timestamp"
status_tsv="$run_dir/checks.tsv"
required_checks_file="$run_dir/required_checks.txt"
external_step_timeout_s="${TFG_RELEASE_STEP_TIMEOUT:-300}"
pytest_timeout_s="${TFG_RELEASE_PYTEST_TIMEOUT:-360}"
heartbeat_s="${TFG_RELEASE_HEARTBEAT_SECONDS:-15}"
mkdir -p "$evidence_root"
if ! mkdir "$run_dir"; then
  printf '[FAIL] El directorio de evidencia HRI ya existe: %s\n' "$run_dir" >&2
  exit 2
fi
: >"$status_tsv"
printf '%s\n' "${required_checks[@]}" >"$required_checks_file"
release_status="PASS"
finalized="false"
execution_complete="false"
termination_signal=""
active_step=""
active_started="0"
active_log_path=""
active_runner_pid=""

if ! [[ "$heartbeat_s" =~ ^[1-9][0-9]*$ ]]; then
  printf '[FAIL] TFG_RELEASE_HEARTBEAT_SECONDS debe ser un entero positivo: %s\n' "$heartbeat_s" >&2
  exit 2
fi
if ! [[ "$external_step_timeout_s" =~ ^[1-9][0-9]*$ ]]; then
  printf '[FAIL] TFG_RELEASE_STEP_TIMEOUT debe ser un entero positivo: %s\n' "$external_step_timeout_s" >&2
  exit 2
fi
if ! [[ "$pytest_timeout_s" =~ ^[1-9][0-9]*$ ]]; then
  printf '[FAIL] TFG_RELEASE_PYTEST_TIMEOUT debe ser un entero positivo: %s\n' "$pytest_timeout_s" >&2
  exit 2
fi

log() {
  printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"
}

record_result() {
  local name="$1"
  local status="$2"
  local duration="$3"
  local log_path="$4"
  printf '%s\t%s\t%s\t%s\n' "$name" "$status" "$duration" "$log_path" >>"$status_tsv"
  if [[ "$status" != "PASS" ]]; then
    release_status="FAIL"
  fi
}

result_recorded() {
  local name="$1"
  awk -F '\t' -v expected="$name" '$1 == expected { found = 1 } END { exit !found }' "$status_tsv"
}

publish_incomplete_marker() {
  RUN_DIR="$run_dir" \
  EVIDENCE_ROOT="$evidence_root" \
  TIMESTAMP="$timestamp" \
  STARTED_AT="$started_at" \
  GIT_COMMIT="$git_commit_current" \
  GIT_BRANCH="$git_branch_current" \
  PYTEST_SCOPE="$pytest_scope" \
  REQUIRED_CHECKS_FILE="$required_checks_file" \
  "$python_bin" - <<'PY'
from __future__ import annotations

import json
import os
from pathlib import Path


def atomic_write(path: Path, content: str) -> None:
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(content, encoding="utf-8")
    temporary.replace(path)


run_dir = Path(os.environ["RUN_DIR"])
required = Path(os.environ["REQUIRED_CHECKS_FILE"]).read_text(
    encoding="utf-8"
).splitlines()
report = {
    "schema": "tfg.hri-offline-release.v2",
    "version": "2026.07.hri-offline-release-v2",
    "timestamp": os.environ["TIMESTAMP"],
    "recorded_at": os.environ["STARTED_AT"],
    "git": {
        "branch": os.environ["GIT_BRANCH"],
        "commit": os.environ["GIT_COMMIT"],
    },
    "status": "INCOMPLETE",
    "complete": False,
    "scope": "offline_hri_no_robot_no_ros_gui",
    "pytest_scope": os.environ["PYTEST_SCOPE"],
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
        "timestamps_fresh": False,
    },
}
payload = json.dumps(report, indent=2, ensure_ascii=True) + "\n"
atomic_write(run_dir / "summary.json", payload)
atomic_write(Path(os.environ["EVIDENCE_ROOT"]) / "latest.json", payload)
PY
}

finalize() {
  local exit_code=$?
  local final_rc="$exit_code"
  local report_rc=0
  local duration=0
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
    duration="$(( $(date +%s) - active_started ))"
    record_result "$active_step" "INTERRUPTED" "$duration" "$active_log_path"
  fi
  if (( exit_code != 0 )); then
    release_status="FAIL"
  fi
  RELEASE_STATUS="$release_status" \
  EXECUTION_COMPLETE="$execution_complete" \
  TERMINATION_SIGNAL="$termination_signal" \
  RUN_DIR="$run_dir" \
  EVIDENCE_ROOT="$evidence_root" \
  STATUS_TSV="$status_tsv" \
  REQUIRED_CHECKS_FILE="$required_checks_file" \
  TIMESTAMP="$timestamp" \
  STARTED_AT="$started_at" \
  STARTED_EPOCH="$started_epoch" \
  FINISHED_AT="$finished_at" \
  FINISHED_EPOCH="$finished_epoch" \
  GIT_COMMIT="$git_commit_current" \
  GIT_BRANCH="$git_branch_current" \
  PYTEST_SCOPE="$pytest_scope" \
  "$python_bin" - <<'PY' || report_rc=$?
from __future__ import annotations

from collections import Counter
import json
import os
import re
import time
from pathlib import Path


def atomic_write(path: Path, content: str) -> None:
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(content, encoding="utf-8")
    temporary.replace(path)


run_dir = Path(os.environ["RUN_DIR"])
rows = []
for line in Path(os.environ["STATUS_TSV"]).read_text(encoding="utf-8").splitlines():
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
integrity_ok = (
    os.environ["RELEASE_STATUS"] == "PASS"
    and complete
    and not termination_signal
    and not missing
    and not duplicates
    and not unexpected
    and not non_pass
    and order_valid
    and git_commit_present
    and timestamps_fresh
)
report = {
    "schema": "tfg.hri-offline-release.v2",
    "version": "2026.07.hri-offline-release-v2",
    "timestamp": os.environ["TIMESTAMP"],
    "recorded_at": os.environ["FINISHED_AT"],
    "started_at": os.environ["STARTED_AT"],
    "status": "PASS" if integrity_ok else "FAIL",
    "complete": complete and integrity_ok,
    "scope": "offline_hri_no_robot_no_ros_gui",
    "pytest_scope": os.environ["PYTEST_SCOPE"],
    "git": {
        "branch": os.environ["GIT_BRANCH"],
        "commit": git_commit,
    },
    "freshness": {
        "age_seconds": evidence_age_seconds,
        "max_age_seconds": 300,
        "is_fresh": timestamps_fresh,
    },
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
        "timestamps_fresh": timestamps_fresh,
    },
}
json_payload = json.dumps(report, indent=2, ensure_ascii=True) + "\n"
text_payload = (
    "\n".join(
        [
            f"TFG HRI offline release: {report['status']}",
            f"Timestamp: {report['timestamp']}",
            f"Scope: {report['scope']}",
            f"Pytest scope: {report['pytest_scope']}",
            f"Complete: {str(report['complete']).lower()}",
            "",
            *[
                f"[{item['status']}] {item['name']}"
                for item in required_results
            ],
            "",
        ]
    )
    + "\n"
)
atomic_write(run_dir / "summary.json", json_payload)
atomic_write(run_dir / "summary.txt", text_payload)
evidence_root = Path(os.environ["EVIDENCE_ROOT"])
atomic_write(evidence_root / "latest.json", json_payload)
atomic_write(evidence_root / "latest.txt", text_payload)
(run_dir / ".final_status").write_text(report["status"] + "\n", encoding="ascii")
PY
  if (( report_rc != 0 )); then
    release_status="FAIL"
    final_rc=1
    printf '[FAIL] No se pudo generar la evidencia HRI final (exit=%s).\n' "$report_rc" >&2
  elif [[ -f "$run_dir/.final_status" ]]; then
    release_status="$(<"$run_dir/.final_status")"
    rm -f "$run_dir/.final_status"
  else
    release_status="FAIL"
    final_rc=1
  fi
  if [[ "$release_status" != "PASS" ]]; then
    final_rc=1
  fi
  printf '\n[%s] Evidencia HRI offline: %s\n' "$release_status" "$run_dir"
  trap - EXIT
  exit "$final_rc"
}
trap finalize EXIT

handle_termination() {
  local signal_name="$1"
  local exit_code="$2"
  termination_signal="$signal_name"
  release_status="FAIL"
  if [[ -n "$active_runner_pid" ]] && kill -0 "$active_runner_pid" >/dev/null 2>&1; then
    kill -TERM "$active_runner_pid" >/dev/null 2>&1 || true
  fi
  exit "$exit_code"
}

trap 'handle_termination HUP 129' HUP
trap 'handle_termination INT 130' INT
trap 'handle_termination TERM 143' TERM

publish_incomplete_marker

run_check() {
  local name="$1"
  shift
  local started finished duration log_path
  started="$(date +%s)"
  log_path="$run_dir/$name.log"
  active_step="$name"
  active_started="$started"
  active_log_path="$log_path"
  active_runner_pid=""
  log "INICIO: $name"
  if "$@" >"$log_path" 2>&1; then
    finished="$(date +%s)"
    duration="$((finished - started))"
    record_result "$name" "PASS" "$duration" "$log_path"
    active_step=""
    log "[PASS] $name (${duration}s)"
    return 0
  fi
  finished="$(date +%s)"
  duration="$((finished - started))"
  record_result "$name" "FAIL" "$duration" "$log_path"
  active_step=""
  log "[FAIL] $name (${duration}s)"
  tail -n 80 "$log_path" >&2 || true
  return 1
}

run_external_check() {
  local name="$1"
  local timeout_s="$2"
  shift 2
  local started finished duration log_path exit_code now elapsed last_line next_heartbeat
  started="$(date +%s)"
  log_path="$run_dir/$name.log"
  active_step="$name"
  active_started="$started"
  active_log_path="$log_path"
  log "INICIO: $name (timeout=${timeout_s}s)"
  set +e
  if command -v timeout >/dev/null 2>&1; then
    timeout --foreground -s TERM -k 5 "$timeout_s" "$@" >"$log_path" 2>&1 &
  else
    "$@" >"$log_path" 2>&1 &
  fi
  active_runner_pid=$!
  next_heartbeat=$((SECONDS + heartbeat_s))
  while kill -0 "$active_runner_pid" >/dev/null 2>&1; do
    sleep 1
    if kill -0 "$active_runner_pid" >/dev/null 2>&1 && (( SECONDS >= next_heartbeat )); then
      now="$(date +%s)"
      elapsed="$((now - started))"
      last_line="$(tail -n 1 "$log_path" 2>/dev/null || true)"
      log "PROGRESO: $name sigue activo (${elapsed}s). Log: $log_path"
      if [[ -n "$last_line" ]]; then
        printf '  ultimo: %s\n' "$last_line"
      fi
      next_heartbeat=$((SECONDS + heartbeat_s))
    fi
  done
  wait "$active_runner_pid"
  exit_code=$?
  active_runner_pid=""
  set -e
  finished="$(date +%s)"
  duration="$((finished - started))"
  if (( exit_code == 0 )); then
    record_result "$name" "PASS" "$duration" "$log_path"
    active_step=""
    log "[PASS] $name (${duration}s)"
    return 0
  fi
  if (( exit_code == 124 || exit_code == 137 )); then
    record_result "$name" "TIMEOUT" "$duration" "$log_path"
    log "[FAIL] $name timeout tras ${timeout_s}s"
  elif (( exit_code >= 128 )); then
    record_result "$name" "TERMINATED" "$duration" "$log_path"
    log "[FAIL] $name terminado (exit=${exit_code})"
  else
    record_result "$name" "FAIL" "$duration" "$log_path"
    log "[FAIL] $name (${duration}s, exit=${exit_code})"
  fi
  active_step=""
  tail -n 120 "$log_path" >&2 || true
  return "$exit_code"
}

validate_json_contracts() {
  "$python_bin" -m json.tool config/hri/proactive_assistant_graph.json >/dev/null
  "$python_bin" -m json.tool config/hri/dialogue_playbooks.json >/dev/null
  "$python_bin" -m json.tool config/hri/semantic_frame.schema.json >/dev/null
  "$python_bin" -m json.tool config/hri/non_expert_utterance_corpus.json >/dev/null
}

log "Validacion release HRI offline"
log "Repo: $repo_root"
log "Evidencia: $run_dir"
log "Timeout externo por paso: ${external_step_timeout_s}s"
log "Timeout pytest: ${pytest_timeout_s}s"
log "Latido de progreso: cada ${heartbeat_s}s"

log "Pytest scope: $pytest_scope"
log "Pytest targets: ${pytest_targets[*]}"

run_check "json_contracts" validate_json_contracts
run_external_check "git_diff_check" "$external_step_timeout_s" git diff --check
run_external_check "pytest_fast_offline" "$pytest_timeout_s" \
  env PYTHONUNBUFFERED=1 VOICE_GATEWAY_USE_ROS_ORCHESTRATOR=0 \
  "$python_bin" -m pytest -ra -vv --maxfail=1 --durations=20 "${pytest_targets[@]}"
run_external_check "asr_readiness" "$external_step_timeout_s" \
  "$repo_root/scripts/smoke_asr_readiness.sh"
run_external_check "semantic_interpreter_contract" "$external_step_timeout_s" \
  "$repo_root/scripts/smoke_semantic_interpreter_contract.sh"
run_external_check "hri_command_ledger_contract" "$external_step_timeout_s" \
  "$python_bin" -m pytest -q tests/test_hri_command_ledger.py
run_external_check "go2_bridge_contract" "$external_step_timeout_s" \
  "$python_bin" -m pytest -q \
    tests/test_go2_bridge_events.py \
    tests/test_go2_bridge_translator.py \
    tests/test_go2_bridge_webrtc_publisher.py \
    tests/test_go2_command_bridge_launcher.py
run_external_check "semantic_local_model" "$external_step_timeout_s" \
  "$repo_root/scripts/smoke_semantic_local_model_config.sh"
run_external_check "semantic_gemini_config" "$external_step_timeout_s" \
  "$repo_root/scripts/smoke_semantic_gemini_config.sh"
run_external_check "gpu_watchdog" "$external_step_timeout_s" \
  "$repo_root/scripts/smoke_gpu_watchdog.sh"
run_external_check "perception_inventory_endpoint" "$external_step_timeout_s" \
  "$repo_root/scripts/smoke_perception_inventory.sh"
run_external_check "perception_inventory_audit" "$external_step_timeout_s" \
  "$repo_root/scripts/audit_perception_inventory_contract.sh" \
    --generate-lab-discovery \
    --seed 42 \
    --min-objects 8 \
    --max-objects 8 \
    --output-json "$run_dir/perception_inventory_audit.json"
run_external_check "hri_baseline" "$external_step_timeout_s" "$repo_root/scripts/smoke_hri_baseline.sh"
run_external_check "tts_gateway" "$external_step_timeout_s" \
  env TFG_TTS_SMOKE_OFFLINE=1 PYTHON="$python_bin" "$repo_root/scripts/smoke_tts_gateway.sh"

execution_complete="true"
log "Release HRI offline validada."
