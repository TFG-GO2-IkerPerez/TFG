#!/usr/bin/env bash
set -Eeuo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
host="127.0.0.1"
port="${TFG_SCAN_GRAPHICAL_CONTROL_PORT:-8010}"
debug_port="${TFG_SCAN_GRAPHICAL_DEBUG_PORT:-19231}"
gateway_port="8000"
ros_domain_id="${TFG_SCAN_GRAPHICAL_ROS_DOMAIN_ID:-84}"
startup_timeout_s="${TFG_SCAN_GRAPHICAL_STARTUP_TIMEOUT_S:-300}"
workflow_timeout_s="${TFG_SCAN_GRAPHICAL_WORKFLOW_TIMEOUT_S:-600}"
inventory_timeout_s="${TFG_ORBITAL_GRAPHICAL_INVENTORY_TIMEOUT_S:-${TFG_SCAN_GRAPHICAL_SCAN_TIMEOUT_S:-120}}"
action_timeout_s="${TFG_SCAN_GRAPHICAL_ACTION_TIMEOUT_S:-150}"
cleanup_timeout_s="${TFG_SCAN_GRAPHICAL_CLEANUP_TIMEOUT_S:-60}"
node_bin="${TFG_SCAN_GRAPHICAL_NODE:-$HOME/.local/bin/node}"
chrome_bin="${TFG_SCAN_GRAPHICAL_CHROME:-google-chrome}"
control_python="${TFG_SCAN_GRAPHICAL_CONTROL_PYTHON:-$repo_root/.venv/bin/python}"
timestamp="$(date -u +%Y%m%d-%H%M%S)"
started_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
git_commit="$(git -C "$repo_root" rev-parse HEAD 2>/dev/null || true)"
git_branch="$(git -C "$repo_root" branch --show-current 2>/dev/null || true)"
evidence_dir="$repo_root/var/control_center/orbital-graphical-smokes/$timestamp"
checks_file="$evidence_dir/checks.tsv"
required_checks_file="$evidence_dir/required_checks.txt"
workflow_file="$evidence_dir/workflow.json"
cleanup_file="$evidence_dir/cleanup.json"
semantic_preload_file="$evidence_dir/semantic-preload.json"
runtime_marker="$evidence_dir/runtime-owned.marker"
runtime_pids_file="$evidence_dir/runtime-pids.tsv"
odom_file="$evidence_dir/odom.csv"
action_state_file="$evidence_dir/action-state.csv"
center_server_pid=""
center_server_starttime=""
browser_pid=""
odom_pid=""
odom_starttime=""
action_state_pid=""
action_state_starttime=""
termination_signal=""

required_checks=(
  safe_simulation_preflight
  control_center_ready
  runtime_configured
  browser_ready
  simulation_started_via_ui
  initial_orbital_inventory_fresh
  orbital_inventory_rendered
  material_environment_change_published
  orbital_inventory_revision_refreshed
  ambiguity_rendered
  ordinal_selection_rendered
  safe_action_autoexecuted
  action_chain_preserved
  measured_action_motion
  terminal_ros_truth
  terminal_truth_rendered
  owned_cleanup
)

mkdir -p "$(dirname "$evidence_dir")"
if ! mkdir "$evidence_dir"; then
  printf '[FAIL] Evidence directory already exists: %s\n' "$evidence_dir" >&2
  exit 2
fi
: >"$checks_file"
: >"$runtime_pids_file"
printf '%s\n' "${required_checks[@]}" >"$required_checks_file"

log() {
  printf '[%s] %s\n' "$(date +%H:%M:%S)" "$*"
}

fail() {
  log "FAIL: $*" >&2
  exit 1
}

skip_graphical_prerequisite() {
  log "SKIP: graphical prerequisite unavailable: $*" >&2
  exit 77
}

record_check() {
  printf '%s\t%s\n' "$1" "$2" >>"$checks_file"
}

require_positive_integer() {
  local name="$1"
  local value="$2"
  [[ "$value" =~ ^[1-9][0-9]*$ ]] || fail "$name must be a positive integer; got: $value"
}

require_non_negative_integer() {
  local name="$1"
  local value="$2"
  [[ "$value" =~ ^[0-9]+$ ]] || fail "$name must be a non-negative integer; got: $value"
}

port_is_listening() {
  ss -ltn "sport = :$1" 2>/dev/null | tail -n +2 | grep -q .
}

listener_pid_for_port() {
  local port="$1"
  local listener=""
  listener="$(ss -H -ltnp "sport = :$port" 2>/dev/null | head -n 1 || true)"
  [[ "$listener" =~ pid=([0-9]+) ]] || return 1
  printf '%s' "${BASH_REMATCH[1]}"
}

process_starttime() {
  awk '{print $22}' "/proc/$1/stat" 2>/dev/null || true
}

process_cmdline() {
  tr '\0' ' ' <"/proc/$1/cmdline" 2>/dev/null || true
}

same_owned_process() {
  local pid="$1"
  local expected_starttime="$2"
  local expected_pattern="$3"
  local owner=""
  local current_starttime=""
  local cmdline=""
  [[ "$pid" =~ ^[1-9][0-9]*$ ]] || return 1
  [[ -r "/proc/$pid/stat" && -r "/proc/$pid/cmdline" ]] || return 1
  owner="$(stat -c '%u' "/proc/$pid" 2>/dev/null || true)"
  [[ "$owner" == "$(id -u)" ]] || return 1
  current_starttime="$(process_starttime "$pid")"
  [[ -n "$expected_starttime" && "$current_starttime" == "$expected_starttime" ]] || return 1
  cmdline="$(process_cmdline "$pid")"
  [[ "$cmdline" =~ $expected_pattern ]]
}

terminate_owned_process() {
  local pid="$1"
  local expected_starttime="$2"
  local expected_pattern="$3"
  local group_mode="${4:-false}"
  local deadline=0
  local target="$pid"
  if [[ ! -r "/proc/$pid/stat" ]]; then
    return 0
  fi
  if [[ "$(process_starttime "$pid")" != "$expected_starttime" ]]; then
    return 0
  fi
  same_owned_process "$pid" "$expected_starttime" "$expected_pattern" || return 1
  if [[ "$group_mode" == "true" ]]; then
    local pgid
    pgid="$(ps -o pgid= -p "$pid" 2>/dev/null | tr -d ' ' || true)"
    [[ "$pgid" == "$pid" ]] || return 1
    target="-$pid"
  fi
  kill -TERM -- "$target" >/dev/null 2>&1 || true
  deadline=$((SECONDS + cleanup_timeout_s))
  while same_owned_process "$pid" "$expected_starttime" "$expected_pattern" && (( SECONDS < deadline )); do
    sleep 0.2
  done
  if same_owned_process "$pid" "$expected_starttime" "$expected_pattern"; then
    kill -KILL -- "$target" >/dev/null 2>&1 || true
  fi
  ! same_owned_process "$pid" "$expected_starttime" "$expected_pattern"
}

guard_safe_environment() {
  local env_file="$repo_root/.env"
  ENV_FILE="$env_file" python3 - <<'PY'
from __future__ import annotations

import os
import re
import shlex
from pathlib import Path

truthy = {"1", "true", "yes", "on", "y", "si"}
unsafe: list[str] = []

for name in (
    "TFG_GO2_REAL_MOTION_ENABLE",
    "TFG_GO2_REAL_NAV_ENABLE",
    "TFG_GO2_REAL_ARM_ENABLE",
    "TFG_GO2_REAL_FULL_ENABLE",
):
    if os.environ.get(name, "").strip().lower() in truthy:
        unsafe.append(f"inherited {name} enables real hardware")

target = os.environ.get("TFG_TARGET_MODE", "").strip().upper()
if target and target != "SIMULATION":
    unsafe.append(f"inherited TFG_TARGET_MODE={target!r} is not SIMULATION")

env_file = Path(os.environ["ENV_FILE"])
if env_file.is_file():
    assignments: dict[str, tuple[str, int]] = {}
    name_re = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
    for line_number, raw in enumerate(env_file.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        if "=" not in line:
            continue
        name, raw_value = line.split("=", 1)
        name = name.strip()
        if not name_re.fullmatch(name):
            continue
        try:
            values = shlex.split(raw_value, comments=False, posix=True)
            value = values[0] if values else ""
        except ValueError:
            value = raw_value.strip().strip("\"'")
        assignments[name] = (value.strip(), line_number)

    configured_target = assignments.get("TFG_TARGET_MODE")
    if configured_target and configured_target[0].upper() != "SIMULATION":
        unsafe.append(
            f"{env_file}:{configured_target[1]} sets TFG_TARGET_MODE={configured_target[0]!r}"
        )
    for name in (
        "TFG_GO2_REAL_MOTION_ENABLE",
        "TFG_GO2_REAL_NAV_ENABLE",
        "TFG_GO2_REAL_ARM_ENABLE",
        "TFG_GO2_REAL_FULL_ENABLE",
    ):
        configured = assignments.get(name)
        if configured and configured[0].lower() in truthy:
            unsafe.append(f"{env_file}:{configured[1]} enables {name}")
    for name in ("TFG_SIM_ROS_LOCALHOST_ONLY", "ROS_LOCALHOST_ONLY"):
        configured = assignments.get(name)
        if configured and configured[0] != "1":
            unsafe.append(f"{env_file}:{configured[1]} does not isolate {name}")
    for name in (
        "TFG_SIM_CYCLONEDDS_URI",
        "TFG_SIM_VOICE_GATEWAY_CYCLONEDDS_URI",
        "VOICE_GATEWAY_CYCLONEDDS_URI",
    ):
        configured = assignments.get(name)
        if configured and configured[0]:
            unsafe.append(f"{env_file}:{configured[1]} customizes {name}")

if unsafe:
    for item in unsafe:
        print(f"[FAIL] unsafe simulation environment: {item}")
    raise SystemExit(1)
PY
}

check_no_existing_runtime() {
  local pid_file="$repo_root/var/voice_nav2_demo/latest/pids.env"
  local pid=""
  local name=""
  if port_is_listening "$gateway_port"; then
    fail "Voice Gateway port $gateway_port is already in use; no foreign runtime will be stopped."
  fi
  if pgrep -x gzserver >/dev/null 2>&1; then
    fail "Gazebo is already active; no foreign simulation will be stopped."
  fi
  local existing_container=""
  existing_container="$(docker compose -f "$repo_root/compose/compose.yaml" --profile hw-release \
    ps -q voice-gateway-hw-release 2>/dev/null || true)"
  [[ -z "$existing_container" ]] || \
    fail "Voice Gateway container $existing_container already exists; no foreign container will be reused or stopped."
  validate_preloaded_semantic_model
  if [[ -f "$pid_file" ]]; then
    while IFS='=' read -r name pid; do
      [[ "$pid" =~ ^[1-9][0-9]*$ ]] || continue
      if kill -0 "$pid" >/dev/null 2>&1; then
        fail "Existing demo process $name=$pid is alive; no foreign process will be stopped."
      fi
    done <"$pid_file"
  fi
  port_is_listening "$port" && fail "Control Center port $port is already in use."
  port_is_listening "$debug_port" && fail "Chrome debug port $debug_port is already in use."
  return 0
}

prepared_semantic_model() {
  local model=""
  if [[ -f "$repo_root/scripts/source_prepared_semantic_env.sh" ]]; then
    model="$(
      set +u
      # shellcheck disable=SC1091
      source "$repo_root/scripts/source_prepared_semantic_env.sh" >/dev/null 2>&1 || exit 0
      printf '%s' "${VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_MODEL:-}"
    )"
  fi
  printf '%s' "$model"
}

record_semantic_preload() {
  local status="$1"
  local expected_model="$2"
  local loaded_models="$3"
  SEMANTIC_PRELOAD_FILE="$semantic_preload_file" \
  SEMANTIC_PRELOAD_STATUS="$status" \
  EXPECTED_SEMANTIC_MODEL="$expected_model" \
  LOADED_SEMANTIC_MODELS="$loaded_models" \
  python3 - <<'PY'
import json
import os
from pathlib import Path

models = [item for item in os.environ["LOADED_SEMANTIC_MODELS"].split("\n") if item]
payload = {
    "status": os.environ["SEMANTIC_PRELOAD_STATUS"],
    "expected_promoted_model": os.environ["EXPECTED_SEMANTIC_MODEL"] or None,
    "loaded_models": models,
    "owned_by_smoke": False,
    "cleanup": "preserved",
}
Path(os.environ["SEMANTIC_PRELOAD_FILE"]).write_text(
    json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
)
PY
}

validate_preloaded_semantic_model() {
  local expected_model=""
  local loaded_models=""
  local model=""
  expected_model="$(prepared_semantic_model)"
  if ! command -v ollama >/dev/null 2>&1; then
    record_semantic_preload "ollama_unavailable" "$expected_model" ""
    return 0
  fi
  loaded_models="$(ollama ps 2>/dev/null | awk 'NR > 1 && NF { print $1 }')"
  if [[ -z "$loaded_models" ]]; then
    record_semantic_preload "not_loaded" "$expected_model" ""
    return 0
  fi
  [[ -n "$expected_model" ]] || \
    fail "Ollama has a loaded model but the promoted semantic contract did not identify one; no foreign model will be unloaded."
  while IFS= read -r model; do
    [[ -n "$model" ]] || continue
    [[ "$model" == "$expected_model" ]] || \
      fail "Ollama model $model is not the expected promoted model $expected_model; no foreign model will be unloaded."
  done <<<"$loaded_models"
  record_semantic_preload "expected_promoted_model_preloaded" "$expected_model" "$loaded_models"
}

wait_http() {
  local url="$1"
  local timeout_s="$2"
  local output="$3"
  local deadline=$((SECONDS + timeout_s))
  while (( SECONDS < deadline )); do
    if curl -fsS --max-time 3 "$url" >"$output" 2>/dev/null; then
      return 0
    fi
    sleep 1
  done
  return 1
}

snapshot_runtime_pids() {
  local source_file="$repo_root/var/voice_nav2_demo/latest/pids.env"
  local name=""
  local pid=""
  local starttime=""
  local pgid=""
  local cmdline=""
  : >"$runtime_pids_file"
  [[ -f "$source_file" ]] || return 0
  while IFS='=' read -r name pid; do
    [[ "$pid" =~ ^[1-9][0-9]*$ ]] || continue
    [[ -r "/proc/$pid/stat" ]] || continue
    starttime="$(process_starttime "$pid")"
    pgid="$(ps -o pgid= -p "$pid" 2>/dev/null | tr -d ' ' || true)"
    cmdline="$(process_cmdline "$pid")"
    printf '%s\t%s\t%s\t%s\t%s\n' "$name" "$pid" "$starttime" "$pgid" "$cmdline" >>"$runtime_pids_file"
  done <"$source_file"
}

terminate_captured_runtime_pids() {
  local name=""
  local pid=""
  local starttime=""
  local pgid=""
  local cmdline=""
  local failed=0
  while IFS=$'\t' read -r name pid starttime pgid cmdline; do
    [[ -n "$pid" ]] || continue
    if same_owned_process "$pid" "$starttime" '(voice_nav2|gzserver|gzclient|rviz2|nav2|robot_state_publisher|turtlebot|ros2|component_container)'; then
      if ! terminate_owned_process \
        "$pid" "$starttime" \
        '(voice_nav2|gzserver|gzclient|rviz2|nav2|robot_state_publisher|turtlebot|ros2|component_container)' true; then
        printf '[WARN] captured process group could not be stopped: %s=%s\n' "$name" "$pid" >&2
        failed=1
      fi
    fi
  done <"$runtime_pids_file"
  while IFS=$'\t' read -r name pid starttime pgid cmdline; do
    [[ -n "$pid" ]] || continue
    if same_owned_process "$pid" "$starttime" '.*'; then
      printf '[WARN] captured process still alive: %s=%s\n' "$name" "$pid" >&2
      failed=1
    fi
  done <"$runtime_pids_file"
  return "$failed"
}

cleanup_owned() {
  local cleanup_status="PASS"
  local runtime_stop_status="not_started"
  local browser_stop_status="not_started"
  local center_stop_status="not_started"
  local odom_stop_status="not_started"
  local action_state_stop_status="not_started"
  local container_stop_status="not_started"

  log "Cleaning only smoke-owned processes"
  if [[ -n "$odom_pid" ]]; then
    if terminate_owned_process "$odom_pid" "$odom_starttime" 'ros2 topic echo /odom.*pose\.pose' true; then
      odom_stop_status="stopped"
    else
      odom_stop_status="ownership_check_failed"
      cleanup_status="FAIL"
    fi
  fi
  if [[ -n "$action_state_pid" ]]; then
    if terminate_owned_process "$action_state_pid" "$action_state_starttime" \
      'ros2 topic echo /tfg/hri/action_state.*--field data' true; then
      action_state_stop_status="stopped"
    else
      action_state_stop_status="ownership_check_failed"
      cleanup_status="FAIL"
    fi
  fi
  if [[ -f "$runtime_marker" ]]; then
    snapshot_runtime_pids
    runtime_stop_status="recorded_process_groups"
    if ! terminate_captured_runtime_pids; then
      runtime_stop_status="failed"
      cleanup_status="FAIL"
    fi
    local owned_container_id=""
    owned_container_id="$(docker compose -f "$repo_root/compose/compose.yaml" --profile hw-release \
      ps -q voice-gateway-hw-release 2>/dev/null || true)"
    if [[ "$owned_container_id" =~ ^[0-9a-f]{12,64}$ ]]; then
      if docker rm -f "$owned_container_id" >/dev/null 2>&1 && \
        ! docker inspect "$owned_container_id" >/dev/null 2>&1; then
        container_stop_status="removed_exact_id"
      else
        container_stop_status="exact_id_removal_failed"
        cleanup_status="FAIL"
      fi
    else
      container_stop_status="not_found"
    fi
    local gateway_deadline=$((SECONDS + cleanup_timeout_s))
    while port_is_listening "$gateway_port" && ((SECONDS < gateway_deadline)); do
      sleep 0.2
    done
    if port_is_listening "$gateway_port"; then
      runtime_stop_status="gateway_port_still_open"
      cleanup_status="FAIL"
    fi
  fi

  if [[ -n "$browser_pid" ]]; then
    local browser_starttime
    browser_starttime="$(cat "$evidence_dir/browser.starttime" 2>/dev/null || true)"
    if terminate_owned_process "$browser_pid" "$browser_starttime" "remote-debugging-port=${debug_port}" true; then
      browser_stop_status="stopped"
    else
      browser_stop_status="ownership_check_failed"
      cleanup_status="FAIL"
    fi
  fi

  if [[ -n "$center_server_pid" ]]; then
    if terminate_owned_process "$center_server_pid" "$center_server_starttime" \
      'control_center\.app:create_app' true; then
      center_stop_status="server_stopped"
    else
      center_stop_status="server_ownership_check_failed"
      cleanup_status="FAIL"
    fi
  elif port_is_listening "$port"; then
    center_stop_status="ownership_check_failed"
    cleanup_status="FAIL"
  fi

  if port_is_listening "$port" || port_is_listening "$debug_port"; then
    cleanup_status="FAIL"
  fi
  CLEANUP_STATUS="$cleanup_status" \
  RUNTIME_STOP_STATUS="$runtime_stop_status" \
  BROWSER_STOP_STATUS="$browser_stop_status" \
  CENTER_STOP_STATUS="$center_stop_status" \
  ODOM_STOP_STATUS="$odom_stop_status" \
  ACTION_STATE_STOP_STATUS="$action_state_stop_status" \
  CONTAINER_STOP_STATUS="$container_stop_status" \
  CLEANUP_FILE="$cleanup_file" \
  python3 - <<'PY'
import json
import os
from pathlib import Path

payload = {
    "status": os.environ["CLEANUP_STATUS"],
    "runtime": os.environ["RUNTIME_STOP_STATUS"],
    "browser": os.environ["BROWSER_STOP_STATUS"],
    "control_center": os.environ["CENTER_STOP_STATUS"],
    "odom_capture": os.environ["ODOM_STOP_STATUS"],
    "action_state_capture": os.environ["ACTION_STATE_STOP_STATUS"],
    "voice_gateway_container": os.environ["CONTAINER_STOP_STATUS"],
    "owned_processes_only": True,
}
Path(os.environ["CLEANUP_FILE"]).write_text(
    json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
)
PY
  record_check "owned_cleanup" "$cleanup_status"
  [[ "$cleanup_status" == "PASS" ]]
}

write_summary() {
  local original_rc="$1"
  local summary_rc=0
  ORIGINAL_RC="$original_rc" \
  TERMINATION_SIGNAL="$termination_signal" \
  EVIDENCE_DIR="$evidence_dir" \
  CHECKS_FILE="$checks_file" \
  REQUIRED_CHECKS_FILE="$required_checks_file" \
  WORKFLOW_FILE="$workflow_file" \
  CLEANUP_FILE="$cleanup_file" \
  STARTED_AT="$started_at" \
  GIT_COMMIT="$git_commit" \
  GIT_BRANCH="$git_branch" \
  CONTROL_PORT="$port" \
  DEBUG_PORT="$debug_port" \
  LINK_FILE="${TFG_ORBITAL_GRAPHICAL_EVIDENCE_LINK_FILE:-${TFG_SCAN_FIRST_GRAPHICAL_EVIDENCE_LINK_FILE:-}}" \
  python3 - <<'PY' || summary_rc=$?
from __future__ import annotations

from collections import Counter
import hashlib
import json
import os
from pathlib import Path


def load_json(path: Path) -> dict[str, object]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def artifact(path: Path) -> dict[str, object] | None:
    if not path.is_file():
        return None
    content = path.read_bytes()
    return {
        "path": str(path),
        "size_bytes": len(content),
        "sha256": hashlib.sha256(content).hexdigest(),
    }


root = Path(os.environ["EVIDENCE_DIR"])
rows: list[dict[str, str]] = []
for line in Path(os.environ["CHECKS_FILE"]).read_text(encoding="utf-8").splitlines():
    if not line:
        continue
    name, status = line.split("\t", 1)
    rows.append({"name": name, "status": status})
required = Path(os.environ["REQUIRED_CHECKS_FILE"]).read_text(encoding="utf-8").splitlines()
counts = Counter(row["name"] for row in rows)
missing = [name for name in required if counts[name] == 0]
duplicates = [name for name, count in counts.items() if count > 1]
unexpected = [row["name"] for row in rows if row["name"] not in required]
non_pass = [row for row in rows if row["status"] != "PASS"]
workflow = load_json(Path(os.environ["WORKFLOW_FILE"]))
cleanup = load_json(Path(os.environ["CLEANUP_FILE"]))
original_rc = int(os.environ["ORIGINAL_RC"])
skip_reason = str(workflow.get("skip_reason") or "")

if original_rc == 0 and not missing and not duplicates and not unexpected and not non_pass:
    status = "PASS"
elif original_rc == 77 and cleanup.get("status") == "PASS" and skip_reason:
    status = "SKIP"
else:
    status = "FAIL"

summary = {
    "schema": "tfg.control-center-orbital-graphical-smoke.v2",
    "status": status,
    "complete": status == "PASS",
    "skip_reason": skip_reason or None,
    "exit_code": original_rc,
    "termination_signal": os.environ["TERMINATION_SIGNAL"] or None,
    "started_at": os.environ["STARTED_AT"],
    "recorded_at": __import__("datetime").datetime.now(
        __import__("datetime").timezone.utc
    ).isoformat(timespec="seconds"),
    "git": {"commit": os.environ["GIT_COMMIT"], "branch": os.environ["GIT_BRANCH"]},
    "ports": {
        "control_center": int(os.environ["CONTROL_PORT"]),
        "chrome_debug": int(os.environ["DEBUG_PORT"]),
        "voice_gateway": 8000,
    },
    "truth_sources": {
        "terminal_topic": "/tfg/hri/action_state",
        "terminal_snapshot": "/api/runtime/action-state",
        "terminal_events": "/api/runtime/events-snapshot",
        "inventory": "/api/perception/inventory",
        "inventory_ros_topic": "/tfg/perception/detections",
        "inventory_health_ros_topic": "/tfg/perception/health",
        "material_environment_change": "/api/update-environment",
        "physical_simulation": "/odom",
        "terminal_ros_topic": "/tfg/hri/action_state",
    },
    "required_checks": required,
    "checks": rows,
    "integrity": {
        "missing_checks": missing,
        "duplicate_checks": duplicates,
        "unexpected_checks": unexpected,
        "non_pass_checks": non_pass,
        "owned_cleanup": cleanup.get("status") == "PASS",
    },
    "cleanup": cleanup,
    "evidence": {
        "workflow": artifact(Path(os.environ["WORKFLOW_FILE"])),
        "screenshot": artifact(root / "control-center-workflow.png"),
        "odom": artifact(root / "odom.csv"),
        "action_state": artifact(root / "action-state.csv"),
        "semantic_preload": artifact(root / "semantic-preload.json"),
        "cleanup": artifact(Path(os.environ["CLEANUP_FILE"])),
    },
}
summary_path = root / "summary.json"
summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
manifest = {
    "schema": "tfg.control-center-orbital-graphical-evidence.v2",
    "status": status,
    "complete": status == "PASS",
    "skip_reason": skip_reason or None,
    "log_dir": str(root),
    "summary": artifact(summary_path),
    "workflow": artifact(Path(os.environ["WORKFLOW_FILE"])),
    "screenshot": artifact(root / "control-center-workflow.png"),
    "odom": artifact(root / "odom.csv"),
    "action_state": artifact(root / "action-state.csv"),
    "semantic_preload": artifact(root / "semantic-preload.json"),
}
payload = json.dumps(manifest, indent=2, sort_keys=True) + "\n"
latest = root.parent / "latest.json"
latest.write_text(payload, encoding="utf-8")
if os.environ["LINK_FILE"]:
    Path(os.environ["LINK_FILE"]).write_text(payload, encoding="utf-8")
(root / ".summary-status").write_text(status + "\n", encoding="ascii")
PY
  return "$summary_rc"
}

finalize() {
  local original_rc=$?
  local cleanup_rc=0
  local summary_rc=0
  local summary_status="FAIL"
  trap - EXIT HUP INT TERM
  set +e
  cleanup_owned || cleanup_rc=$?
  if (( cleanup_rc != 0 )) && (( original_rc == 0 || original_rc == 77 )); then
    original_rc=1
  fi
  write_summary "$original_rc" || summary_rc=$?
  if (( summary_rc == 0 )) && [[ -f "$evidence_dir/.summary-status" ]]; then
    summary_status="$(<"$evidence_dir/.summary-status")"
    rm -f "$evidence_dir/.summary-status"
  fi
  log "Evidence: $evidence_dir/summary.json"
  case "$summary_status" in
    PASS)
      log "PASS graphical orbital Control Center smoke"
      exit 0
      ;;
    SKIP)
      log "SKIP graphical orbital prerequisite unavailable"
      exit 77
      ;;
    *)
      log "FAIL graphical orbital Control Center smoke"
      exit 1
      ;;
  esac
}

handle_termination() {
  termination_signal="$1"
  exit "$2"
}

for command_name in bash curl docker flock git pgrep ps python3 ros2 setsid ss stat stdbuf timeout; do
  command -v "$command_name" >/dev/null 2>&1 || fail "Missing required command: $command_name"
done
[[ -x "$node_bin" ]] || fail "Modern Node executable is unavailable: $node_bin"
[[ -x "$control_python" ]] || fail "Control Center Python executable is unavailable: $control_python"
command -v xwininfo >/dev/null 2>&1 || skip_graphical_prerequisite "xwininfo is unavailable"
command -v "$chrome_bin" >/dev/null 2>&1 || skip_graphical_prerequisite "Graphical Chrome executable is unavailable: $chrome_bin"
for pair in \
  "TFG_SCAN_GRAPHICAL_CONTROL_PORT:$port" \
  "TFG_SCAN_GRAPHICAL_DEBUG_PORT:$debug_port" \
  "TFG_SCAN_GRAPHICAL_STARTUP_TIMEOUT_S:$startup_timeout_s" \
  "TFG_SCAN_GRAPHICAL_WORKFLOW_TIMEOUT_S:$workflow_timeout_s" \
  "TFG_ORBITAL_GRAPHICAL_INVENTORY_TIMEOUT_S:$inventory_timeout_s" \
  "TFG_SCAN_GRAPHICAL_ACTION_TIMEOUT_S:$action_timeout_s" \
  "TFG_SCAN_GRAPHICAL_CLEANUP_TIMEOUT_S:$cleanup_timeout_s"; do
  require_positive_integer "${pair%%:*}" "${pair#*:}"
done
require_non_negative_integer TFG_SCAN_GRAPHICAL_ROS_DOMAIN_ID "$ros_domain_id"
(( port <= 65535 && debug_port <= 65535 && ros_domain_id <= 232 )) || fail "Port or ROS domain is out of range."
[[ "$port" != "$debug_port" && "$port" != "$gateway_port" && "$debug_port" != "$gateway_port" ]] || fail "Smoke ports must be distinct."
[[ "$port" == "8010" ]] || fail "The current Voice Gateway CORS contract only supports the canonical Control Center port 8010."
[[ -n "${DISPLAY:-}" ]] || skip_graphical_prerequisite "DISPLAY is not set"
timeout --foreground --kill-after=1s 5s xwininfo -root -tree >/dev/null 2>&1 || \
  skip_graphical_prerequisite "DISPLAY does not point to a usable X11 session: $DISPLAY"

exec 9>"$repo_root/var/control_center/orbital-graphical-smoke.lock"
flock -n 9 || fail "Another graphical orbital smoke already owns the runtime lock."

guard_safe_environment || fail "Unsafe environment prevents simulation-only smoke."
check_no_existing_runtime
record_check "safe_simulation_preflight" "PASS"

export TFG_TARGET_MODE="SIMULATION"
export TFG_SIM_ROS_LOCALHOST_ONLY="1"
export ROS_LOCALHOST_ONLY="1"
export TFG_SIM_ROS_DOMAIN_ID="$ros_domain_id"
export ROS_DOMAIN_ID="$ros_domain_id"
export TFG_SIM_RMW_IMPLEMENTATION="rmw_cyclonedds_cpp"
export RMW_IMPLEMENTATION="rmw_cyclonedds_cpp"
export TFG_DISCOVERY_SEED="${TFG_DISCOVERY_SEED:-42}"
export TFG_DISCOVERY_MIN_OBJECTS="${TFG_DISCOVERY_MIN_OBJECTS:-8}"
export TFG_DISCOVERY_MAX_OBJECTS="${TFG_DISCOVERY_MAX_OBJECTS:-8}"
export TFG_GO2_REAL_MOTION_ENABLE="0"
export TFG_GO2_REAL_NAV_ENABLE="0"
export TFG_GO2_REAL_ARM_ENABLE="0"
export TFG_GO2_REAL_FULL_ENABLE="0"
export TFG_GO2_ALLOW_SUPERVISED_PUBLISH="0"
export TFG_GO2_BRIDGE_ARMED="0"
export TFG_GO2_BRIDGE_BACKEND="dry_run"
export TFG_GO2_COMMAND_TRANSPORT="audit_log"
export TFG_GO2_ROBOT_IP=""
unset CYCLONEDDS_URI TFG_SIM_CYCLONEDDS_URI TFG_SIM_VOICE_GATEWAY_CYCLONEDDS_URI VOICE_GATEWAY_CYCLONEDDS_URI

trap finalize EXIT
trap 'handle_termination HUP 129' HUP
trap 'handle_termination INT 130' INT
trap 'handle_termination TERM 143' TERM

cd "$repo_root"
log "Starting owned Control Center Uvicorn on $host:$port"
setsid env \
  TFG_REPO_ROOT="$repo_root" \
  PYTHONPATH="$repo_root/ros2_ws/src/apps/control_center${PYTHONPATH:+:$PYTHONPATH}" \
  "$control_python" -m uvicorn control_center.app:create_app --factory --host "$host" --port "$port" \
  >"$evidence_dir/control-center.out.log" 2>"$evidence_dir/control-center.err.log" &
center_server_pid="$!"
center_server_starttime="$(process_starttime "$center_server_pid")"

wait_http "http://${host}:${port}/api/control/health" 70 "$evidence_dir/control-health.json" || \
  fail "Control Center did not become healthy."
record_check "control_center_ready" "PASS"
listener_server_pid="$(listener_pid_for_port "$port" || true)"
[[ "$listener_server_pid" == "$center_server_pid" ]] || \
  fail "Control Center listener PID does not match the smoke-owned server on port $port."
same_owned_process "$center_server_pid" "$center_server_starttime" 'control_center\.app:create_app' || \
  fail "Control Center server PID failed ownership validation."

curl -fsS -X POST -H 'Content-Type: application/json' \
  -d "{\"ros_domain_id\":\"$ros_domain_id\",\"rmw_implementation\":\"rmw_cyclonedds_cpp\",\"ros_localhost_only\":\"1\",\"target_mode\":\"SIMULATION\",\"default_scenario\":\"lab_discovery\",\"default_backend\":\"mock\",\"go2_interface\":\"\"}" \
  "http://${host}:${port}/api/control/runtime-config" >"$evidence_dir/runtime-config.json"
record_check "runtime_configured" "PASS"

log "Starting owned /odom truth capture on ROS domain $ros_domain_id"
# shellcheck disable=SC2016  # Positional parameters expand in the owned child shell.
setsid bash -c '
  set -eo pipefail
  set +u
  source "$1/scripts/source_ros_env.sh"
  exec stdbuf -oL ros2 topic echo /odom nav_msgs/msg/Odometry --field pose.pose --csv
' _ "$repo_root" >"$odom_file" 2>"$evidence_dir/odom.err" &
odom_pid="$!"
odom_starttime="$(process_starttime "$odom_pid")"
odom_owner_ready="false"
for _ in $(seq 1 50); do
  if same_owned_process "$odom_pid" "$odom_starttime" 'ros2 topic echo /odom.*pose\.pose'; then
    odom_owner_ready="true"
    break
  fi
  sleep 0.1
done
[[ "$odom_owner_ready" == "true" ]] || \
  fail "The owned /odom capture process failed its ownership check."

log "Starting owned terminal ROS truth capture on $ros_domain_id"
# shellcheck disable=SC2016  # Positional parameters expand in the owned child shell.
setsid bash -c '
  set -eo pipefail
  set +u
  source "$1/scripts/source_ros_env.sh"
  exec stdbuf -oL ros2 topic echo /tfg/hri/action_state std_msgs/msg/String --field data --csv
' _ "$repo_root" >"$action_state_file" 2>"$evidence_dir/action-state.err" &
action_state_pid="$!"
action_state_starttime="$(process_starttime "$action_state_pid")"
action_state_owner_ready="false"
for _ in $(seq 1 50); do
  if same_owned_process "$action_state_pid" "$action_state_starttime" \
    'ros2 topic echo /tfg/hri/action_state.*--field data'; then
    action_state_owner_ready="true"
    break
  fi
  sleep 0.1
done
[[ "$action_state_owner_ready" == "true" ]] || \
  fail "The owned /tfg/hri/action_state capture process failed its ownership check."

log "Starting owned visible Chrome with DevTools control"
setsid "$chrome_bin" \
  --user-data-dir="$evidence_dir/chrome-profile" \
  --remote-debugging-port="$debug_port" \
  --remote-allow-origins='*' \
  --no-first-run \
  --no-default-browser-check \
  --disable-background-networking \
  --disable-component-update \
  --disable-sync \
  --window-size=1440,1000 \
  about:blank >"$evidence_dir/chrome.out.log" 2>"$evidence_dir/chrome.err.log" &
browser_pid="$!"
process_starttime "$browser_pid" >"$evidence_dir/browser.starttime"
wait_http "http://${host}:${debug_port}/json/version" 30 "$evidence_dir/chrome-version.json" || \
  fail "Chrome DevTools endpoint did not become ready."

BASE_URL="http://${host}:${port}" \
GATEWAY_URL="http://${host}:${gateway_port}" \
DEBUG_URL="http://${host}:${debug_port}" \
CHECKS_FILE="$checks_file" \
WORKFLOW_FILE="$workflow_file" \
SCREENSHOT_FILE="$evidence_dir/control-center-workflow.png" \
ODOM_FILE="$odom_file" \
ACTION_STATE_FILE="$action_state_file" \
RUNTIME_MARKER="$runtime_marker" \
STARTUP_TIMEOUT_MS="$((startup_timeout_s * 1000))" \
INVENTORY_TIMEOUT_MS="$((inventory_timeout_s * 1000))" \
ACTION_TIMEOUT_MS="$((action_timeout_s * 1000))" \
timeout --foreground --kill-after=15s "${workflow_timeout_s}s" "$node_bin" - <<'NODE'
const fs = require("node:fs");

const baseUrl = process.env.BASE_URL;
const gatewayUrl = process.env.GATEWAY_URL;
const debugUrl = process.env.DEBUG_URL;
const checksFile = process.env.CHECKS_FILE;
const workflowFile = process.env.WORKFLOW_FILE;
const screenshotFile = process.env.SCREENSHOT_FILE;
const odomFile = process.env.ODOM_FILE;
const runtimeMarker = process.env.RUNTIME_MARKER;
const startupTimeoutMs = Number(process.env.STARTUP_TIMEOUT_MS);
const inventoryTimeoutMs = Number(process.env.INVENTORY_TIMEOUT_MS);
const actionTimeoutMs = Number(process.env.ACTION_TIMEOUT_MS);

const report = {
  schema: "tfg.control-center-orbital-graphical-workflow.v2",
  status: "RUNNING",
  skip_reason: null,
  started_at: new Date().toISOString(),
  browser: { graphical: true, engine: "google-chrome", automation: "cdp" },
  steps: [],
  snapshots: [],
  prerequisites: [],
  fetches: [],
};

function saveReport() {
  fs.writeFileSync(workflowFile, `${JSON.stringify(report, null, 2)}\n`, "utf8");
}

function check(name, status) {
  fs.appendFileSync(checksFile, `${name}\t${status}\n`, "utf8");
}

function step(name, evidence = {}) {
  report.steps.push({ name, at: new Date().toISOString(), evidence });
  saveReport();
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

class CdpClient {
  constructor(socket) {
    this.socket = socket;
    this.nextId = 1;
    this.pending = new Map();
    socket.addEventListener("message", (event) => {
      const message = JSON.parse(String(event.data));
      if (!message.id || !this.pending.has(message.id)) return;
      const { resolve, reject, timer } = this.pending.get(message.id);
      clearTimeout(timer);
      this.pending.delete(message.id);
      if (message.error) reject(new Error(`${message.error.code}: ${message.error.message}`));
      else resolve(message.result || {});
    });
  }

  static async connect(url) {
    const socket = new WebSocket(url);
    await new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error("CDP WebSocket timeout")), 10000);
      socket.addEventListener("open", () => { clearTimeout(timer); resolve(); }, { once: true });
      socket.addEventListener("error", () => { clearTimeout(timer); reject(new Error("CDP WebSocket error")); }, { once: true });
    });
    return new CdpClient(socket);
  }

  send(method, params = {}, timeoutMs = 15000) {
    const id = this.nextId++;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        this.pending.delete(id);
        reject(new Error(`CDP timeout: ${method}`));
      }, timeoutMs);
      this.pending.set(id, { resolve, reject, timer });
      this.socket.send(JSON.stringify({ id, method, params }));
    });
  }

  close() {
    this.socket.close();
  }
}

let cdp = null;

async function evaluate(expression, timeoutMs = 20000) {
  const response = await cdp.send("Runtime.evaluate", {
    expression,
    awaitPromise: true,
    returnByValue: true,
    userGesture: true,
  }, timeoutMs);
  if (response.exceptionDetails) {
    throw new Error(response.exceptionDetails.exception?.description || response.exceptionDetails.text);
  }
  return response.result?.value;
}

async function waitFor(expression, description, timeoutMs = 30000) {
  const deadline = Date.now() + timeoutMs;
  let last = null;
  while (Date.now() < deadline) {
    last = await evaluate(expression).catch((error) => ({ error: error.message }));
    if (last === true) return;
    await sleep(250);
  }
  throw new Error(`Timeout waiting for ${description}; last=${JSON.stringify(last)}`);
}

async function click(selector) {
  const encoded = JSON.stringify(selector);
  const result = await evaluate(`(() => {
    const element = document.querySelector(${encoded});
    if (!element) return { ok: false, reason: "missing" };
    if (element.disabled) return { ok: false, reason: "disabled", title: element.title };
    element.scrollIntoView({ block: "center" });
    element.click();
    return { ok: true, text: element.textContent.trim() };
  })()`);
  if (!result?.ok) throw new Error(`Cannot click ${selector}: ${JSON.stringify(result)}`);
  return result;
}

async function setValue(selector, value) {
  const encodedSelector = JSON.stringify(selector);
  const encodedValue = JSON.stringify(value);
  const result = await evaluate(`(() => {
    const element = document.querySelector(${encodedSelector});
    if (!element) return false;
    element.value = ${encodedValue};
    element.dispatchEvent(new Event("input", { bubbles: true }));
    element.dispatchEvent(new Event("change", { bubbles: true }));
    return true;
  })()`);
  if (!result) throw new Error(`Cannot set ${selector}`);
}

async function setChecked(selector, checked) {
  const encoded = JSON.stringify(selector);
  const result = await evaluate(`(() => {
    const element = document.querySelector(${encoded});
    if (!element) return false;
    element.checked = ${checked ? "true" : "false"};
    element.dispatchEvent(new Event("change", { bubbles: true }));
    return true;
  })()`);
  if (!result) throw new Error(`Cannot set checkbox ${selector}`);
}

async function submitText(text) {
  await setValue("#text-command", text);
  const submitted = await evaluate(`(() => {
    const form = document.querySelector("#text-command-form");
    if (!form) return false;
    form.requestSubmit();
    return true;
  })()`);
  if (!submitted) throw new Error("Text command form unavailable");
}

async function pageJson(url, options = {}) {
  const expression = `(async () => {
    const response = await fetch(${JSON.stringify(url)}, ${JSON.stringify(options)});
    const text = await response.text();
    let body = text;
    try { body = JSON.parse(text); } catch {}
    return { ok: response.ok, status: response.status, body };
  })()`;
  return evaluate(expression, 30000);
}

async function domSnapshot(label) {
  const snapshot = await evaluate(`(() => ({
    label: ${JSON.stringify(label)},
    url: location.href,
    title: document.title,
    mode: document.querySelector("#mode-pill")?.textContent?.trim() || "",
    operation: document.querySelector("#operation-pill")?.textContent?.trim() || "",
    gateway: document.querySelector("#gateway-pill")?.textContent?.trim() || "",
    runtime_action: document.querySelector("#runtime-action-value")?.textContent?.trim() || "",
    runtime_phase: document.querySelector("#runtime-phase-value")?.textContent?.trim() || "",
    runtime_action_id: document.querySelector("#runtime-action-id-value")?.textContent?.trim() || "",
    runtime_command_id: document.querySelector("#runtime-command-id-value")?.textContent?.trim() || "",
    perception_summary: document.querySelector("#perception-summary")?.textContent?.trim() || "",
    perception_chips: Array.from(document.querySelectorAll("#perception-list .perception-chip")).map((item) => item.textContent.trim()),
    perception_scan_status: document.querySelector("#perception-scan-status")?.textContent?.trim() || "",
    perception_source: document.querySelector("#perception-source-value")?.title || document.querySelector("#perception-source-value")?.textContent?.trim() || "",
    perception_revision: document.querySelector("#perception-revision-value")?.title || document.querySelector("#perception-revision-value")?.textContent?.trim() || "",
    perception_change: document.querySelector("#perception-change-value")?.textContent?.trim() || "",
    perception_readiness: document.querySelector("#perception-readiness-status")?.textContent?.trim() || "",
    perception_readiness_updated: document.querySelector("#perception-readiness-updated")?.textContent?.trim() || "",
    robot_response: document.querySelector("#robot-response")?.textContent?.trim() || "",
    candidate: document.querySelector("#candidate-value")?.textContent?.trim() || "",
    execution_status: document.querySelector("#execution-status")?.textContent?.trim() || "",
    alternatives: Array.from(document.querySelectorAll("#hri-alternatives-list button")).map((button) => ({
      text: button.textContent.trim(), disabled: button.disabled, title: button.title,
    })),
  }))()`);
  report.snapshots.push(snapshot);
  saveReport();
  return snapshot;
}

function odomSamples() {
  let content = "";
  try {
    content = fs.readFileSync(odomFile, "utf8");
  } catch (error) {
    return { samples: [], error: error.message };
  }
  const samples = [];
  for (const line of content.split(/\r?\n/)) {
    const values = line.split(",").map((value) => Number(value.trim()));
    if (values.length < 2 || values.slice(0, 2).some((value) => !Number.isFinite(value))) continue;
    const [x, y] = values;
    samples.push({ x, y });
  }
  return { samples, error: null };
}

function measuredNavigation(goal, baselineSampleCount) {
  const captured = odomSamples();
  const baseline = Math.max(0, Number(baselineSampleCount) - 1);
  const samples = captured.samples.slice(baseline);
  let pathDistanceM = 0;
  for (let index = 1; index < samples.length; index += 1) {
    pathDistanceM += Math.hypot(
      samples[index].x - samples[index - 1].x,
      samples[index].y - samples[index - 1].y,
    );
  }
  const finalPose = samples.at(-1) || null;
  const goalValid = goal && Number.isFinite(Number(goal.x_m)) && Number.isFinite(Number(goal.y_m));
  const finalErrorM = finalPose && goalValid
    ? Math.hypot(finalPose.x - Number(goal.x_m), finalPose.y - Number(goal.y_m))
    : null;
  return {
    valid: !captured.error
      && samples.length >= 5
      && pathDistanceM >= 0.15
      && finalErrorM !== null
      && finalErrorM <= 0.45,
    reason: captured.error
      ? `cannot read odometry capture: ${captured.error}`
      : samples.length < 5
        ? `only ${samples.length} post-dispatch odometry samples are available`
        : pathDistanceM < 0.15
          ? `post-dispatch path distance ${pathDistanceM.toFixed(3)} m is below 0.15 m`
          : finalErrorM === null
            ? "selected inventory item has no finite approach_goal"
            : `final pose error ${finalErrorM.toFixed(3)} m exceeds 0.45 m`,
    source: "/odom nav_msgs/msg/Odometry pose.pose",
    baseline_sample_count: Number(baselineSampleCount),
    total_sample_count: captured.samples.length,
    action_sample_count: samples.length,
    path_distance_m: pathDistanceM,
    first_action_pose: samples[0] || null,
    final_pose: finalPose,
    selected_approach_goal: goal || null,
    final_goal_error_m: finalErrorM,
    minimum_path_distance_m: 0.15,
    maximum_goal_error_m: 0.45,
  };
}

function actionStateSamples() {
  let content = "";
  try {
    content = fs.readFileSync(process.env.ACTION_STATE_FILE, "utf8");
  } catch (error) {
    return { samples: [], error: error.message };
  }
  const samples = [];
  for (const line of content.split(/\r?\n/)) {
    if (!line.trim()) continue;
    try {
      const decoded = JSON.parse(line);
      const payload = typeof decoded === "string" ? JSON.parse(decoded) : decoded;
      if (payload && typeof payload === "object") samples.push(payload);
    } catch {}
  }
  return { samples, error: null };
}

async function waitForTerminalRosState(terminal) {
  const deadline = Date.now() + 10000;
  let captured = actionStateSamples();
  while (Date.now() < deadline) {
    const state = captured.samples.findLast((sample) => (
      sample.action === "find_visual_target"
      && sample.phase === "completed"
      && sample.action_id === terminal.action_id
      && sample.command_id === terminal.command_id
    ));
    if (state) return { captured, state };
    await sleep(100);
    captured = actionStateSamples();
  }
  return { captured, state: null };
}

function orbitalInventoryEvidence(payload, options = {}) {
  const inventory = payload?.inventory || {};
  const health = payload?.health || {};
  const camera = health?.camera || {};
  const gate = payload?.scan_gate || {};
  const detections = Array.isArray(inventory.detections) ? inventory.detections : [];
  const revision = String(inventory.updated_at || "");
  const inventoryAtMs = Date.parse(revision);
  const healthAtMs = Date.parse(String(health.updated_at || ""));
  const nowMs = Date.now();
  const reasons = [];
  if (payload?.topic !== "/tfg/perception/detections") reasons.push(`inventory topic=${payload?.topic}`);
  if (payload?.health_topic !== "/tfg/perception/health") reasons.push(`health topic=${payload?.health_topic}`);
  if (payload?.monitor_available !== true) reasons.push("inventory ROS monitor unavailable");
  if (payload?.health_monitor_available !== true) reasons.push("health ROS monitor unavailable");
  if (inventory.available !== true) reasons.push("inventory unavailable");
  if (inventory.scenario !== "lab_discovery") reasons.push(`scenario=${inventory.scenario}`);
  if (inventory.mode !== "orbital_simulated_inventory") reasons.push(`mode=${inventory.mode}`);
  if (inventory.source !== "simulated_orbital_camera_ground_truth") reasons.push(`source=${inventory.source}`);
  if (!Number.isFinite(inventoryAtMs) || nowMs - inventoryAtMs > 5000 || inventoryAtMs - nowMs > 2000) {
    reasons.push(`inventory revision is not fresh: ${revision}`);
  }
  if (options.previousRevision && revision === options.previousRevision) {
    reasons.push("inventory revision did not change");
  }
  if (options.publishedAfterMs && (!Number.isFinite(inventoryAtMs) || inventoryAtMs < options.publishedAfterMs)) {
    reasons.push("inventory revision predates the material environment change");
  }
  if (health.state !== "ready" || health.motion_target_ready !== true) reasons.push(`health state=${health.state}`);
  if (health.source !== "simulated_orbital_camera_ground_truth") reasons.push(`health source=${health.source}`);
  if (!Number.isFinite(healthAtMs) || nowMs - healthAtMs > 5000 || healthAtMs - nowMs > 2000) {
    reasons.push(`health timestamp is not fresh: ${health.updated_at}`);
  }
  if (camera.primary !== "external_orbital") reasons.push(`primary camera=${camera.primary}`);
  if (camera.base_rotation_required !== false) reasons.push("orbital inventory requires base rotation");
  if (camera.fresh !== true || !Number.isFinite(Number(camera.frame_age_seconds)) || Number(camera.frame_age_seconds) > 2.0) {
    reasons.push(`orbital camera is not fresh: ${JSON.stringify(camera)}`);
  }
  if (gate.scan_ready !== true || gate.allowed !== true) reasons.push(`perception gate is closed: ${JSON.stringify(gate)}`);
  if (detections.length < 2) reasons.push(`only ${detections.length} detections`);
  if (Number(inventory.detection_count) !== detections.length) reasons.push("inventory detection_count is incoherent");
  if (Number(inventory.summary?.motion_ready_count) !== detections.length) reasons.push("not every orbital detection is motion-ready");
  const nonAuthoritative = detections.filter((item) => (
    !item?.object_id
    || item.source !== "simulated_orbital_camera_ground_truth"
    || item.localized !== true
    || item.validated !== true
    || item.motion_target_ready !== true
    || item.stale === true
    || item.observed_in_current_frame === false
  )).map((item) => item?.object_id || "unknown");
  if (nonAuthoritative.length) reasons.push(`non-authoritative detections: ${nonAuthoritative.join(", ")}`);
  return {
    valid: reasons.length === 0,
    reasons,
    revision,
    inventory_age_s: Number.isFinite(inventoryAtMs) ? (nowMs - inventoryAtMs) / 1000 : null,
    health_age_s: Number.isFinite(healthAtMs) ? (nowMs - healthAtMs) / 1000 : null,
    detection_count: detections.length,
    authoritative_detection_count: detections.length - nonAuthoritative.length,
    camera: {
      primary: camera.primary || null,
      fresh: camera.fresh === true,
      frame_age_seconds: camera.frame_age_seconds ?? null,
      base_rotation_required: camera.base_rotation_required,
    },
    gate: {
      allowed: gate.allowed,
      scan_ready: gate.scan_ready,
      phase: gate.phase || null,
    },
  };
}

async function waitForOrbitalInventory(options = {}) {
  const deadline = Date.now() + inventoryTimeoutMs;
  let last = null;
  while (Date.now() < deadline) {
    const candidate = await pageJson(`${gatewayUrl}/api/perception/inventory`);
    const evidence = orbitalInventoryEvidence(candidate.body, options);
    last = { response_ok: candidate.ok, response_status: candidate.status, evidence, payload: candidate.body };
    if (candidate.ok && evidence.valid) return last;
    await sleep(250);
  }
  throw new Error(`Timeout waiting for fresh authoritative orbital inventory; last=${JSON.stringify(last)}`);
}

async function captureScreenshot() {
  if (!cdp) return;
  await evaluate(`document.querySelector("#runtime-action-value")?.scrollIntoView({ block: "center" })`).catch(() => {});
  const capture = await cdp.send("Page.captureScreenshot", { format: "png", fromSurface: true });
  fs.writeFileSync(screenshotFile, Buffer.from(capture.data, "base64"));
}

async function main() {
  let targets = [];
  for (let attempt = 0; attempt < 40; attempt += 1) {
    targets = await fetch(`${debugUrl}/json/list`).then((response) => response.json()).catch(() => []);
    if (targets.length) break;
    await sleep(250);
  }
  const target = targets.find((item) => item.type === "page");
  if (!target?.webSocketDebuggerUrl) throw new Error("No Chrome page target is available");
  cdp = await CdpClient.connect(target.webSocketDebuggerUrl);
  await cdp.send("Page.enable");
  await cdp.send("Runtime.enable");
  await cdp.send("Page.addScriptToEvaluateOnNewDocument", {
    source: `(() => {
      const originalFetch = window.fetch.bind(window);
      window.__tfgSmokeFetches = [];
      window.fetch = async (...args) => {
        const input = args[0];
        const init = args[1] || {};
        const url = typeof input === "string" ? input : input?.url || String(input);
        const method = String(init.method || input?.method || "GET").toUpperCase();
        const startedAt = new Date().toISOString();
        try {
          const response = await originalFetch(...args);
          if (/\\/api\\/(control\\/(start-simulation|state)|dialogue-turn|dialogue-execute|preview-command|runtime\\/action-state|runtime\\/events-snapshot|perception\\/inventory|environment|update-environment)/.test(url)) {
            const text = await response.clone().text();
            let body = text.slice(0, 200000);
            try { body = JSON.parse(body); } catch {}
            window.__tfgSmokeFetches.push({ url, method, status: response.status, ok: response.ok, started_at: startedAt, body });
            window.__tfgSmokeFetches = window.__tfgSmokeFetches.slice(-200);
          }
          return response;
        } catch (error) {
          window.__tfgSmokeFetches.push({ url, method, started_at: startedAt, error: String(error) });
          throw error;
        }
      };
    })();`,
  });
  await cdp.send("Page.navigate", { url: `${baseUrl}/control` });
  await waitFor(
    `document.readyState === "complete" && document.title === "Centro de Control TFG"`,
    "Control Center document",
    30000,
  );
  await waitFor(`document.querySelector("#mode-pill")?.textContent?.includes("IDLE") === true`, "initial IDLE UI", 30000);
  check("browser_ready", "PASS");
  step("browser_ready", await domSnapshot("browser_ready"));

  await setChecked("#assistant-speech-check", false);
  await setValue("#scenario-select", "lab_discovery");
  await setValue("#backend-select", "mock");
  await setChecked("#visualizers-check", false);
  await waitFor(`document.querySelector("#start-simulation-button")?.disabled === false`, "enabled simulation launch control", 15000);
  fs.writeFileSync(runtimeMarker, `${new Date().toISOString()}\n`, "utf8");
  await click("#start-simulation-button");
  await waitFor(
    `document.querySelector("#mode-pill")?.textContent?.includes("SIMULATION") === true
      && document.querySelector("#operation-pill")?.textContent?.includes("running") === true
      && document.querySelector("#gateway-pill")?.textContent?.includes("activo") === true`,
    "simulation ready after UI launch",
    startupTimeoutMs,
  );
  check("simulation_started_via_ui", "PASS");
  step("simulation_started_via_ui", await domSnapshot("simulation_ready"));

  const health = await pageJson(`${gatewayUrl}/api/health`);
  if (health.body?.target_mode !== "SIMULATION" || health.body?.deployment_profile !== "SIMULATION") {
    throw new Error(`Gateway is not simulation-only: ${JSON.stringify(health.body)}`);
  }
  const initialOrbital = await waitForOrbitalInventory();
  const firstInventory = initialOrbital.payload?.inventory || {};
  const firstRevision = String(firstInventory.updated_at || "");
  check("initial_orbital_inventory_fresh", "PASS");
  step("initial_orbital_inventory_fresh", {
    validation: initialOrbital.evidence,
    inventory: firstInventory,
    health: initialOrbital.payload?.health || {},
    scan_gate: initialOrbital.payload?.scan_gate || {},
  });

  await waitFor(
    `document.querySelectorAll("#perception-list .perception-chip").length >= 2
      && document.querySelector("#perception-scan-status")?.textContent?.trim() === "Inventario listo"
      && document.querySelector("#perception-source-value")?.title === "simulated_orbital_camera_ground_truth"
      && document.querySelector("#perception-summary")?.textContent?.includes("La vista esta actualizada.") === true`,
    "fresh orbital inventory rendered by the Control Center",
    inventoryTimeoutMs,
  );
  const inventoryUi = await domSnapshot("orbital_inventory_rendered");
  const detectionCount = Array.isArray(firstInventory.detections) ? firstInventory.detections.length : 0;
  const renderedRevisionMs = Date.parse(inventoryUi.perception_revision);
  if (!firstRevision
    || detectionCount < 2
    || inventoryUi.perception_chips.length < 2
    || inventoryUi.perception_chips.length > 10
    || inventoryUi.perception_source !== "simulated_orbital_camera_ground_truth"
    || inventoryUi.perception_scan_status !== "Inventario listo"
    || !Number.isFinite(renderedRevisionMs)
    || Date.now() - renderedRevisionMs > 10000
    || !inventoryUi.perception_readiness_updated.includes("Telemetria actual")) {
    throw new Error(`Rendered orbital inventory lacks fresh authoritative evidence: ${JSON.stringify(inventoryUi)}`);
  }
  check("orbital_inventory_rendered", "PASS");
  step("orbital_inventory_rendered", {
    api_revision: firstRevision,
    rendered_revision: inventoryUi.perception_revision,
    api_detection_count: detectionCount,
    rendered_detection_count: inventoryUi.perception_chips.length,
    ui: inventoryUi,
  });

  const changeName = `smoke_change_${Date.now()}`;
  const changeRequestedAtMs = Date.now();
  const changed = await pageJson(`${gatewayUrl}/api/update-environment`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      name: changeName,
      x_m: 2.6,
      y_m: -1.4,
      source: "orbital_graphical_smoke_environment_change",
      kind: "semantic_zone",
      confidence: 1.0,
      validated: true,
    }),
  });
  if (!changed.ok || changed.body?.accepted !== true) throw new Error("Environment change endpoint rejected the bounded change event");
  const changeAcceptedAtMs = Date.now();
  const changedEnvironment = await pageJson(`${gatewayUrl}/api/environment`);
  const changedZone = (changedEnvironment.body?.known_zones || []).find((zone) => (
    zone?.name === changeName
    && Number(zone?.x_m) === 2.6
    && Number(zone?.y_m) === -1.4
  ));
  if (!changedZone) {
    throw new Error("Material environment change was not published before the orbital refresh observation");
  }
  check("material_environment_change_published", "PASS");
  step("material_environment_change_published", {
    change: changed.body,
    changed_zone: changedZone,
    requested_at: new Date(changeRequestedAtMs).toISOString(),
    accepted_at: new Date(changeAcceptedAtMs).toISOString(),
    previous_revision: firstRevision,
  });

  const refreshedOrbital = await waitForOrbitalInventory({
    previousRevision: firstRevision,
    publishedAfterMs: changeAcceptedAtMs,
  });
  const refreshedInventory = refreshedOrbital.payload?.inventory || {};
  const refreshedRevision = String(refreshedInventory.updated_at || "");
  await waitFor(
    `(() => {
      const revision = document.querySelector("#perception-revision-value")?.title || "";
      const revisionMs = Date.parse(revision);
      return revision !== ${JSON.stringify(firstRevision)}
        && Number.isFinite(revisionMs)
        && revisionMs >= ${changeAcceptedAtMs};
    })()`,
    "post-change orbital revision rendered by the Control Center",
    inventoryTimeoutMs,
  );
  const refreshedUi = await domSnapshot("orbital_inventory_revision_refreshed");
  check("orbital_inventory_revision_refreshed", "PASS");
  step("orbital_inventory_revision_refreshed", {
    previous_revision: firstRevision,
    refreshed_revision: refreshedRevision,
    validation: refreshedOrbital.evidence,
    ui: refreshedUi,
  });

  const eventBaseline = await pageJson(`${gatewayUrl}/api/runtime/events-snapshot`);
  const baselineIds = (eventBaseline.body?.events || []).map((event) => Number(event.id) || 0);
  const baselineEventId = baselineIds.length ? Math.max(...baselineIds) : 0;
  const ambiguityTurnBaseline = await evaluate(
    `window.__tfgSmokeFetches.filter((item) => item.url.includes("/api/dialogue-turn")).length`,
  );
  await submitText("robot, acercate a la pelota");
  await waitFor(
    `document.querySelector("#hri-alternatives-panel")?.hidden === false
      && document.querySelectorAll("#hri-alternatives-list button").length >= 2`,
    "ambiguity alternatives in UI",
    30000,
  );
  const ambiguousUi = await domSnapshot("ambiguity_rendered");
  const ambiguityFetches = await evaluate(`window.__tfgSmokeFetches.filter((item) => item.url.includes("/api/dialogue-turn"))`);
  const ambiguousDialogue = ambiguityFetches.at(-1)?.body || {};
  if (ambiguityFetches.length <= ambiguityTurnBaseline
    || ambiguousDialogue.auto_execution?.dispatched === true
    || ambiguousDialogue.execution_ready === true
    || !Array.isArray(ambiguousDialogue.ambiguity_candidates)
    || ambiguousDialogue.ambiguity_candidates.length < 2) {
    throw new Error(`Ambiguous object reference crossed the execution boundary: ${JSON.stringify(ambiguousDialogue)}`);
  }
  check("ambiguity_rendered", "PASS");
  step("ambiguity_rendered", { ui: ambiguousUi, dialogue: ambiguousDialogue });

  let odomBaseline = odomSamples();
  const odomBaselineDeadline = Date.now() + 10000;
  while (!odomBaseline.error && odomBaseline.samples.length < 1 && Date.now() < odomBaselineDeadline) {
    await sleep(100);
    odomBaseline = odomSamples();
  }
  if (odomBaseline.error || odomBaseline.samples.length < 1) {
    throw new Error(`No /odom baseline is available before autoexecution: ${JSON.stringify(odomBaseline)}`);
  }
  const ordinalTurnBaseline = ambiguityFetches.length;
  const browserExecuteBaseline = await evaluate(
    `window.__tfgSmokeFetches.filter((item) => item.url.includes("/api/dialogue-execute")).length`,
  );
  await submitText("la segunda");
  await waitFor(
    `(() => {
      const turns = window.__tfgSmokeFetches.filter((item) => item.url.includes("/api/dialogue-turn"));
      const body = turns.at(-1)?.body || {};
      const renderedResponse = document.querySelector("#robot-response")?.textContent?.trim() || "";
      const renderedExecution = document.querySelector("#execution-status")?.textContent?.trim() || "";
      return turns.length > ${ordinalTurnBaseline}
        && body.auto_execution?.enabled === true
        && body.auto_execution?.eligible === true
        && body.auto_execution?.dispatched === true
        && renderedResponse === String(body.spoken_response || "").trim()
        && renderedExecution.startsWith("Accion ");
    })()`,
    "ordinal selection to autoexecute safely",
    30000,
  );
  const selectedUi = await domSnapshot("ordinal_selection_rendered");
  const dialogueFetches = await evaluate(`window.__tfgSmokeFetches.filter((item) => item.url.includes("/api/dialogue-turn"))`);
  const selectedDialogue = dialogueFetches.at(-1)?.body || {};
  const automatic = selectedDialogue.auto_execution || {};
  const automaticHandoff = automatic.execution || {};
  const dispatch = automaticHandoff.execution || {};
  const command = dispatch.command || {};
  const expectedObjectId = String(selectedDialogue.object_id || command.parameters?.object_id || "");
  const browserExecuteCount = await evaluate(
    `window.__tfgSmokeFetches.filter((item) => item.url.includes("/api/dialogue-execute")).length`,
  );
  if (!expectedObjectId
    || selectedDialogue.command?.parameters?.object_id !== expectedObjectId
    || selectedDialogue.execution_ready !== false
    || selectedDialogue.manual_confirmation_required !== false
    || selectedDialogue.spoken_response !== selectedUi.robot_response) {
    throw new Error(`Ordinal UI selection did not preserve one exact object_id and rendered response: ${JSON.stringify({ selectedDialogue, selectedUi })}`);
  }
  check("ordinal_selection_rendered", "PASS");
  step("ordinal_selection_rendered", { expected_object_id: expectedObjectId, ui: selectedUi, dialogue: selectedDialogue });

  if (automatic.enabled !== true
    || automatic.eligible !== true
    || automatic.dispatched !== true
    || automatic.policy !== "simulation_safe_actions_only"
    || automatic.completion_requires_action_state !== true
    || browserExecuteCount !== browserExecuteBaseline
    || command.action !== "find_visual_target"
    || command.parameters?.object_id !== expectedObjectId
    || command.parameters?.target_name !== expectedObjectId
    || dispatch.outcome?.executed !== true) {
    throw new Error(`Safe simulated autoexecution lost selected object truth or required manual confirmation: ${JSON.stringify({ automatic, browserExecuteBaseline, browserExecuteCount })}`);
  }
  check("safe_action_autoexecuted", "PASS");
  step("safe_action_autoexecuted", {
    expected_object_id: expectedObjectId,
    browser_dialogue_execute_requests: browserExecuteCount - browserExecuteBaseline,
    automatic,
  });

  await waitFor(
    `(() => {
      const action = document.querySelector("#runtime-action-value")?.textContent || "";
      const phase = document.querySelector("#runtime-phase-value")?.textContent?.trim() || "";
      return /buscar|visual/i.test(action) && phase === "completed";
    })()`,
    "selected action terminal truth in UI",
    actionTimeoutMs,
  );
  const terminalApi = await pageJson(`${gatewayUrl}/api/runtime/action-state`);
  const terminalUi = await domSnapshot("terminal_truth_rendered");
  const events = await pageJson(`${gatewayUrl}/api/runtime/events-snapshot?last_id=${baselineEventId}`);
  const matchingEvents = (events.body?.events || []).filter((event) => (
    event.state?.action === "find_visual_target"
    && (!event.state?.action_id || event.state.action_id === terminalApi.body?.state?.action_id)
  ));
  const phases = matchingEvents.map((event) => String(event.state?.phase || ""));
  const terminal = terminalApi.body?.state || {};
  const navigatingIndex = phases.indexOf("navigating");
  const completedIndex = phases.lastIndexOf("completed");
  if (terminal.action !== "find_visual_target"
    || terminal.phase !== "completed"
    || terminal.target !== String(command.target || "")
    || terminal.action_id !== terminalUi.runtime_action_id
    || String(terminal.command_id || "-") !== terminalUi.runtime_command_id
    || navigatingIndex < 0
    || completedIndex <= navigatingIndex) {
    throw new Error(`UI terminal truth does not match runtime events: ${JSON.stringify({ terminal, terminalUi, phases })}`);
  }
  const selectedInventoryItem = (refreshedInventory.detections || [])
    .find((item) => String(item?.object_id || "") === expectedObjectId);
  if (!selectedInventoryItem
    || selectedInventoryItem.source !== "simulated_orbital_camera_ground_truth"
    || selectedInventoryItem.motion_target_ready !== true) {
    throw new Error(`Selected object lacks authoritative orbital motion evidence: ${JSON.stringify(selectedInventoryItem)}`);
  }
  const navigationEvidence = measuredNavigation(
    selectedInventoryItem.approach_goal,
    odomBaseline.samples.length,
  );
  if (!navigationEvidence.valid) {
    throw new Error(
      `Measured /odom evidence must show non-zero simulated navigation and finish within 0.45 m of the selected orbital approach_goal: ${navigationEvidence.reason}.`,
    );
  }
  check("measured_action_motion", "PASS");
  step("measured_action_motion", navigationEvidence);
  const terminalRos = await waitForTerminalRosState(terminal);
  if (!terminalRos.state) {
    throw new Error(
      `Direct /tfg/hri/action_state capture lacks the terminal selected action: ${JSON.stringify(terminalRos.captured)}`,
    );
  }
  if (terminalRos.state.target !== terminal.target
    || terminalRos.state.action_id !== terminal.action_id
    || terminalRos.state.command_id !== terminal.command_id) {
    throw new Error(`Direct terminal ROS truth broke the selected action chain: ${JSON.stringify({ terminal, terminalRos: terminalRos.state })}`);
  }
  check("terminal_ros_truth", "PASS");
  step("terminal_ros_truth", {
    terminal_ros_state: terminalRos.state,
    sample_count: terminalRos.captured.samples.length,
  });
  check("action_chain_preserved", "PASS");
  step("action_chain_preserved", {
    object_id: expectedObjectId,
    command,
    selected_inventory_item: selectedInventoryItem,
    approach_goal: selectedInventoryItem.approach_goal,
    runtime_event_phases: phases,
    terminal_api: terminal,
    terminal_ros: terminalRos.state,
    odom: navigationEvidence,
  });
  check("terminal_truth_rendered", "PASS");
  step("terminal_truth_rendered", { terminal, phases, ui: terminalUi, navigation: navigationEvidence });

  report.fetches = await evaluate(`window.__tfgSmokeFetches`);
  report.status = "PASS";
  report.recorded_at = new Date().toISOString();
  saveReport();
}

async function runDriver() {
  let exitCode = 1;
  try {
    saveReport();
    await main();
    exitCode = 0;
  } catch (error) {
    report.status = "FAIL";
    report.error = { name: error.name, message: error.message, stack: error.stack };
    try {
      if (cdp) report.fetches = await evaluate(`window.__tfgSmokeFetches || []`);
    } catch {}
    report.recorded_at = new Date().toISOString();
    saveReport();
  } finally {
    try { await captureScreenshot(); } catch (error) { report.screenshot_error = error.message; saveReport(); }
    if (cdp) cdp.close();
  }
  return exitCode;
}

runDriver().then((exitCode) => process.exit(exitCode)).catch((error) => {
  report.status = "FAIL";
  report.error = { name: error.name, message: error.message, stack: error.stack };
  report.recorded_at = new Date().toISOString();
  saveReport();
  process.exit(1);
});
NODE

python3 - "$evidence_dir/control-center-workflow.png" <<'PY'
from pathlib import Path
import sys

from PIL import Image

path = Path(sys.argv[1])
image = Image.open(path).convert("RGB")
image.thumbnail((320, 240))
pixels = list(image.getdata())
non_white = sum(any(channel < 248 for channel in pixel) for pixel in pixels)
if not pixels or non_white / len(pixels) < 0.02:
    raise SystemExit(f"Control Center screenshot is blank or nearly blank: {path}")
PY
xwininfo -root -tree >"$evidence_dir/windows.txt" 2>"$evidence_dir/windows.err" || true
grep -qiE 'Centro de Control TFG|Google Chrome' "$evidence_dir/windows.txt" || \
  fail "No visible Control Center Chrome window was detected in the graphical session."
