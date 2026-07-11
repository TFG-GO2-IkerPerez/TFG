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

timestamp="$(date +%Y%m%d-%H%M%S)"
evidence_root="$repo_root/var/hri_offline_release"
run_dir="$evidence_root/$timestamp"
status_tsv="$run_dir/checks.tsv"
external_step_timeout_s="${TFG_RELEASE_STEP_TIMEOUT:-300}"
pytest_timeout_s="${TFG_RELEASE_PYTEST_TIMEOUT:-360}"
heartbeat_s="${TFG_RELEASE_HEARTBEAT_SECONDS:-15}"
mkdir -p "$run_dir"
: >"$status_tsv"
release_status="PASS"
finalized="false"

if ! [[ "$heartbeat_s" =~ ^[1-9][0-9]*$ ]]; then
  printf '[FAIL] TFG_RELEASE_HEARTBEAT_SECONDS debe ser un entero positivo: %s\n' "$heartbeat_s" >&2
  exit 2
fi

log() {
  printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"
}

finalize() {
  local exit_code=$?
  if [[ "$finalized" == "true" ]]; then
    return
  fi
  finalized="true"
  if (( exit_code != 0 )); then
    release_status="FAIL"
  fi
  RELEASE_STATUS="$release_status" \
  RUN_DIR="$run_dir" \
  STATUS_TSV="$status_tsv" \
  TIMESTAMP="$timestamp" \
  "$python_bin" - <<'PY'
from __future__ import annotations

import json
import os
from pathlib import Path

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

report = {
    "version": "2026.05.hri-offline-release-v1",
    "timestamp": os.environ["TIMESTAMP"],
    "status": os.environ["RELEASE_STATUS"],
    "scope": "offline_hri_no_robot_no_ros_gui",
    "checks": rows,
}
(run_dir / "summary.json").write_text(
    json.dumps(report, indent=2, ensure_ascii=True) + "\n",
    encoding="utf-8",
)
(run_dir / "summary.txt").write_text(
    "\n".join(
        [
            f"TFG HRI offline release: {report['status']}",
            f"Timestamp: {report['timestamp']}",
            f"Scope: {report['scope']}",
            "",
            *[
                f"[{item['status']}] {item['name']} ({item['duration_s']}s) -> {item['log']}"
                for item in rows
            ],
            "",
        ]
    ),
    encoding="utf-8",
)
PY
  cp "$run_dir/summary.json" "$evidence_root/latest.json"
  cp "$run_dir/summary.txt" "$evidence_root/latest.txt"
  printf '\n[%s] Evidencia HRI offline: %s\n' "$release_status" "$run_dir"
}
trap finalize EXIT

run_check() {
  local name="$1"
  shift
  local started finished duration log_path
  started="$(date +%s)"
  log_path="$run_dir/$name.log"
  log "INICIO: $name"
  if "$@" >"$log_path" 2>&1; then
    finished="$(date +%s)"
    duration="$((finished - started))"
    printf '%s\tPASS\t%s\t%s\n' "$name" "$duration" "$log_path" >>"$status_tsv"
    log "[PASS] $name (${duration}s)"
    return 0
  fi
  finished="$(date +%s)"
  duration="$((finished - started))"
  release_status="FAIL"
  printf '%s\tFAIL\t%s\t%s\n' "$name" "$duration" "$log_path" >>"$status_tsv"
  log "[FAIL] $name (${duration}s)"
  tail -n 80 "$log_path" >&2 || true
  return 1
}

run_external_check() {
  local name="$1"
  local timeout_s="$2"
  shift 2
  local started finished duration log_path exit_code runner_pid now elapsed last_line
  started="$(date +%s)"
  log_path="$run_dir/$name.log"
  log "INICIO: $name (timeout=${timeout_s}s)"
  set +e
  if command -v timeout >/dev/null 2>&1; then
    timeout --foreground -s TERM -k 5 "$timeout_s" "$@" >"$log_path" 2>&1 &
  else
    "$@" >"$log_path" 2>&1 &
  fi
  runner_pid=$!
  while kill -0 "$runner_pid" >/dev/null 2>&1; do
    sleep "$heartbeat_s"
    if kill -0 "$runner_pid" >/dev/null 2>&1; then
      now="$(date +%s)"
      elapsed="$((now - started))"
      last_line="$(tail -n 1 "$log_path" 2>/dev/null || true)"
      log "PROGRESO: $name sigue activo (${elapsed}s). Log: $log_path"
      if [[ -n "$last_line" ]]; then
        printf '  ultimo: %s\n' "$last_line"
      fi
    fi
  done
  wait "$runner_pid"
  exit_code=$?
  set -e
  finished="$(date +%s)"
  duration="$((finished - started))"
  if (( exit_code == 0 )); then
    printf '%s\tPASS\t%s\t%s\n' "$name" "$duration" "$log_path" >>"$status_tsv"
    log "[PASS] $name (${duration}s)"
    return 0
  fi
  release_status="FAIL"
  if (( exit_code == 124 || exit_code == 137 )); then
    printf '%s\tTIMEOUT\t%s\t%s\n' "$name" "$duration" "$log_path" >>"$status_tsv"
    log "[FAIL] $name timeout tras ${timeout_s}s"
  else
    printf '%s\tFAIL\t%s\t%s\n' "$name" "$duration" "$log_path" >>"$status_tsv"
    log "[FAIL] $name (${duration}s, exit=${exit_code})"
  fi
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

if [[ "${TFG_RELEASE_PYTEST_SCOPE:-fast}" == "all" ]]; then
  pytest_targets=(tests)
else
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
  )
fi
log "Pytest scope: ${TFG_RELEASE_PYTEST_SCOPE:-fast}"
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

log "Release HRI offline validada."
