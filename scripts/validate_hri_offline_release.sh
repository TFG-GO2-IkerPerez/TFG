#!/usr/bin/env bash
set -Eeuo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

export TFG_REPO_ROOT="$repo_root"
export VOICE_GATEWAY_TRANSCRIBER="${VOICE_GATEWAY_TRANSCRIBER:-mock}"
export VOICE_GATEWAY_USE_ROS_ORCHESTRATOR="0"
export PYTHONPATH="$repo_root/ros2_ws/src/apps/voice_gateway:$repo_root/ros2_ws/src/core/intent_parser:$repo_root/ros2_ws/src/core/safety_supervisor:$repo_root/ros2_ws/src/core/task_manager:$repo_root/ros2_ws/src/mocks/mock_hw:${PYTHONPATH:-}"

python_bin="${PYTHON:-$repo_root/.venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then
  python_bin="python3"
fi

command -v "$python_bin" >/dev/null 2>&1 || {
  printf '[FAIL] Python no disponible: %s\n' "$python_bin" >&2
  exit 1
}

timestamp="$(date +%Y%m%d-%H%M%S)"
evidence_root="$repo_root/var/hri_offline_release"
run_dir="$evidence_root/$timestamp"
status_tsv="$run_dir/checks.tsv"
mkdir -p "$run_dir"
: >"$status_tsv"
release_status="PASS"
finalized="false"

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

validate_json_contracts() {
  "$python_bin" -m json.tool config/hri/proactive_assistant_graph.json >/dev/null
  "$python_bin" -m json.tool config/hri/dialogue_playbooks.json >/dev/null
  "$python_bin" -m json.tool config/hri/semantic_frame.schema.json >/dev/null
  "$python_bin" -m json.tool config/hri/non_expert_utterance_corpus.json >/dev/null
}

log "Validacion release HRI offline"
log "Repo: $repo_root"
log "Evidencia: $run_dir"

run_check "json_contracts" validate_json_contracts
run_check "git_diff_check" git diff --check
run_check "pytest" "$python_bin" -m pytest tests -q
run_check "hri_baseline" "$repo_root/scripts/smoke_hri_baseline.sh"
run_check "tts_gateway" env TFG_TTS_SMOKE_OFFLINE=1 PYTHON="$python_bin" "$repo_root/scripts/smoke_tts_gateway.sh"

log "Release HRI offline validada."
