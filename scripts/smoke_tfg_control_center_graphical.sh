#!/usr/bin/env bash
set -Eeuo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
port="${TFG_CONTROL_CENTER_GRAPHICAL_PORT:-18130}"
host="127.0.0.1"
base_url="http://${host}:${port}"
api_base="${base_url}/api/control"
scenario="${TFG_CONTROL_CENTER_GRAPHICAL_SCENARIO:-lab_basic}"
backend="${TFG_CONTROL_CENTER_GRAPHICAL_BACKEND:-mock}"
stop_timeout="${TFG_CONTROL_CENTER_GRAPHICAL_STOP_TIMEOUT:-45}"
timestamp="$(date -u +%Y%m%d-%H%M%S)"
started_epoch="$(date +%s)"
started_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
git_commit_current="$(git -C "$repo_root" rev-parse HEAD 2>/dev/null || true)"
git_branch_current="$(git -C "$repo_root" branch --show-current 2>/dev/null || true)"
log_dir="$repo_root/var/control_center/graphical-smokes/$timestamp"
mkdir -p "$(dirname "$log_dir")"
if ! mkdir "$log_dir"; then
  printf '[FAIL] El directorio de evidencia grafica ya existe: %s\n' "$log_dir" >&2
  exit 2
fi

center_pid=""
run_completed="false"
termination_signal=""
checks_tsv="$log_dir/checks.tsv"
required_checks_file="$log_dir/required_checks.txt"
required_checks=(
  control_center_ready
  display_available
  runtime_configured
  simulation_ready
  visualizers_detected
  visual_windows_detected
  visual_render_captured
  emergency_stop_verified
  runtime_stop_verified
  zero_visual_residuals
  final_cleanup
)
: >"$checks_tsv"
printf '%s\n' "${required_checks[@]}" >"$required_checks_file"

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

record_check() {
  local name="$1"
  local status="$2"
  printf '%s\t%s\n' "$name" "$status" >>"$checks_tsv"
}

cleanup_runtime() {
  local cleanup_ok=0
  log "Limpieza final del smoke grafico"
  curl -fsS -X POST "$api_base/stop" >"$log_dir/final_stop.json" 2>"$log_dir/final_stop.err" || true
  "$repo_root/scripts/stop_voice_nav2_demo.sh" \
    >"$log_dir/fallback_stop.log" 2>&1 || cleanup_ok=1
  if [[ -n "$center_pid" ]] && kill -0 "$center_pid" >/dev/null 2>&1; then
    kill "$center_pid" >/dev/null 2>&1 || true
    wait "$center_pid" >/dev/null 2>&1 || true
  fi
  if ! wait_no_visual_residuals; then
    printf '%s\n' "$residual" >"$log_dir/final_residual_processes.txt"
    cleanup_ok=1
  fi
  if ss -ltn 2>/dev/null | grep -q ":${port} "; then
    cleanup_ok=1
  fi
  return "$cleanup_ok"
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

write_verified_stop_evidence() {
  local name="$1"
  local response_path="$2"
  local output_path="$log_dir/${name}_evidence.json"
  local verified_literal
  case "$name" in
    emergency_stop_verified)
      verified_literal='"emergency_stop_verified": true'
      ;;
    runtime_stop_verified)
      verified_literal='"runtime_stop_verified": true'
      ;;
    *)
      fail "Check de parada no soportado para evidencia: $name"
      ;;
  esac
  python3 - "$name" "$response_path" "$output_path" "$verified_literal" <<'PY'
from __future__ import annotations

import json
import sys
from pathlib import Path


name, response_path, output_path, verified_literal = sys.argv[1:]
payload = json.loads(Path(response_path).read_text(encoding="utf-8"))
evidence = {
    name: json.loads("{" + verified_literal + "}")[name],
    "response": payload,
}
temporary = Path(output_path).with_suffix(".tmp")
temporary.write_text(json.dumps(evidence, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
temporary.replace(output_path)
PY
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

wait_for_visual_windows() {
  local deadline=$((SECONDS + stop_timeout))
  local windows_file="$log_dir/visual_windows.txt"
  while (( SECONDS < deadline )); do
    if xwininfo -root -tree >"$windows_file" 2>"$log_dir/visual_windows.err" && \
      grep -qiE 'gazebo|gzclient' "$windows_file" && \
      grep -qiE 'rviz' "$windows_file"; then
      return 0
    fi
    sleep 1
  done
  return 1
}

capture_visual_render() {
  local screenshot="$log_dir/visual-render.png"
  local pixels="$log_dir/visual-render-pixels.json"
  SCREENSHOT="$screenshot" PIXELS="$pixels" python3 - <<'PY'
from __future__ import annotations

import json
import os
from pathlib import Path

from PIL import ImageGrab


try:
    image = ImageGrab.grab(all_screens=True).convert("RGB")
except Exception as exc:
    raise SystemExit(f"No se pudo capturar el escritorio grafico: {exc}") from exc

if image.width < 2 or image.height < 2:
    raise SystemExit(f"Captura invalida: {image.width}x{image.height}")

# A sampled image keeps the validation fast while still rejecting a blank/white capture.
sample = image.copy()
sample.thumbnail((320, 180))
pixels = list(sample.getdata())
non_white = sum(any(channel < 250 for channel in pixel) for pixel in pixels)
ratio = non_white / len(pixels)
if non_white == 0 or ratio < 0.01:
    raise SystemExit(f"Captura visual en blanco o casi blanca (non_white_ratio={ratio:.6f})")

image.save(Path(os.environ["SCREENSHOT"]))
Path(os.environ["PIXELS"]).write_text(
    json.dumps(
        {
            "width": image.width,
            "height": image.height,
            "sample_pixels": len(pixels),
            "non_white_pixels": non_white,
            "non_white_ratio": ratio,
        },
        indent=2,
    )
    + "\n",
    encoding="utf-8",
)
PY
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

publish_incomplete_marker() {
  LOG_DIR="$log_dir" \
  REQUIRED_CHECKS_FILE="$required_checks_file" \
  TIMESTAMP="$timestamp" \
  STARTED_AT="$started_at" \
  GIT_COMMIT="$git_commit_current" \
  GIT_BRANCH="$git_branch_current" \
  SCENARIO="$scenario" \
  BACKEND="$backend" \
  PORT="$port" \
  python3 - <<'PY'
from __future__ import annotations

import json
import os
from pathlib import Path

log_dir = Path(os.environ["LOG_DIR"])
required = Path(os.environ["REQUIRED_CHECKS_FILE"]).read_text(
    encoding="utf-8"
).splitlines()
report = {
    "schema": "tfg.control-center-graphical-smoke.v2",
    "status": "INCOMPLETE",
    "complete": False,
    "port": int(os.environ["PORT"]),
    "scenario": os.environ["SCENARIO"],
    "backend": os.environ["BACKEND"],
    "timestamp": os.environ["TIMESTAMP"],
    "recorded_at": os.environ["STARTED_AT"],
    "git": {
        "branch": os.environ["GIT_BRANCH"],
        "commit": os.environ["GIT_COMMIT"],
    },
    "started_at": os.environ["STARTED_AT"],
    "freshness": {"age_seconds": 0, "max_age_seconds": 300, "is_fresh": False},
    "required_checks": required,
    "required_results": [
        {"name": name, "status": "MISSING"} for name in required
    ],
    "checks": [],
    "integrity": {
        "required_order_valid": False,
        "missing_checks": required,
        "duplicate_checks": [],
        "unexpected_checks": [],
        "non_pass_checks": [],
        "git_commit_present": False,
        "timestamps_fresh": False,
    },
}
temporary = log_dir / ".summary.json.tmp"
temporary.write_text(
    json.dumps(report, indent=2, ensure_ascii=True) + "\n", encoding="utf-8"
)
temporary.replace(log_dir / "summary.json")
PY
}

finalize() {
  local original_rc=$?
  local final_rc="$original_rc"
  local cleanup_status="FAIL"
  local report_rc=0
  local finished_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  local finished_epoch="$(date +%s)"
  trap - EXIT HUP INT TERM
  set +e
  if cleanup_runtime; then
    cleanup_status="PASS"
  else
    final_rc=1
  fi
  record_check "final_cleanup" "$cleanup_status"
  ORIGINAL_RC="$original_rc" \
  RUN_COMPLETED="$run_completed" \
  TERMINATION_SIGNAL="$termination_signal" \
  LOG_DIR="$log_dir" \
  CHECKS_TSV="$checks_tsv" \
  REQUIRED_CHECKS_FILE="$required_checks_file" \
  TIMESTAMP="$timestamp" \
  STARTED_AT="$started_at" \
  STARTED_EPOCH="$started_epoch" \
  FINISHED_AT="$finished_at" \
  FINISHED_EPOCH="$finished_epoch" \
  GIT_COMMIT="$git_commit_current" \
  GIT_BRANCH="$git_branch_current" \
  SCENARIO="$scenario" \
  BACKEND="$backend" \
  PORT="$port" \
  GRAPHICAL_EVIDENCE_LINK_FILE="${TFG_GRAPHICAL_EVIDENCE_LINK_FILE:-}" \
  python3 - <<'PY' || report_rc=$?
from __future__ import annotations

from collections import Counter
import hashlib
import json
import os
import re
import time
from pathlib import Path

log_dir = Path(os.environ["LOG_DIR"])


def atomic_write(path: Path, content: str) -> None:
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(content, encoding="utf-8")
    temporary.replace(path)


def artifact(path: Path) -> dict[str, object] | None:
    if not path.is_file():
        return None
    payload = path.read_bytes()
    return {
        "path": str(path),
        "size_bytes": len(payload),
        "sha256": hashlib.sha256(payload).hexdigest(),
    }


rows = []
for line in Path(os.environ["CHECKS_TSV"]).read_text(encoding="utf-8").splitlines():
    if not line:
        continue
    name, status = line.split("\t", 1)
    rows.append({"name": name, "status": status})
required = Path(os.environ["REQUIRED_CHECKS_FILE"]).read_text(
    encoding="utf-8"
).splitlines()
names = [row["name"] for row in rows]
counts = Counter(names)
missing = [name for name in required if counts[name] == 0]
duplicates = [name for name, count in counts.items() if count > 1]
unexpected = [name for name in names if name not in required]
non_pass = [row["name"] for row in rows if row["status"] != "PASS"]
termination_signal = os.environ["TERMINATION_SIGNAL"]
status_by_name = {row["name"]: row["status"] for row in rows}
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
    os.environ["ORIGINAL_RC"] == "0"
    and os.environ["RUN_COMPLETED"] == "true"
    and not termination_signal
    and names == required
    and not missing
    and not duplicates
    and not unexpected
    and not non_pass
    and git_commit_present
    and timestamps_fresh
)
report = {
    "schema": "tfg.control-center-graphical-smoke.v2",
    "status": "PASS" if integrity_ok else "FAIL",
    "complete": integrity_ok,
    "port": int(os.environ["PORT"]),
    "scenario": os.environ["SCENARIO"],
    "backend": os.environ["BACKEND"],
    "git": {
        "branch": os.environ["GIT_BRANCH"],
        "commit": git_commit,
    },
    "started_at": os.environ["STARTED_AT"],
    "recorded_at": os.environ["FINISHED_AT"],
    "freshness": {
        "age_seconds": evidence_age_seconds,
        "max_age_seconds": 300,
        "is_fresh": timestamps_fresh,
    },
    "emergency_stop_verified": status_by_name.get("emergency_stop_verified") == "PASS",
    "runtime_stop_verified": status_by_name.get("runtime_stop_verified") == "PASS",
    "termination_signal": termination_signal or None,
    "required_checks": required,
    "required_results": required_results,
    "checks": rows,
    "integrity": {
        "required_order_valid": names == required,
        "missing_checks": missing,
        "duplicate_checks": duplicates,
        "unexpected_checks": unexpected,
        "non_pass_checks": non_pass,
        "git_commit_present": git_commit_present,
        "timestamps_fresh": timestamps_fresh,
    },
    "log_dir": str(log_dir),
    "timestamp": os.environ["TIMESTAMP"],
}
stable_manifest = log_dir.parent / "latest.json"
render_artifacts = {
    "visual_render_png": artifact(log_dir / "visual-render.png"),
    "visual_render_pixels": artifact(log_dir / "visual-render-pixels.json"),
}
report["evidence"] = {
    "stable_manifest": str(stable_manifest),
    "artifacts": render_artifacts,
}
summary_path = log_dir / "summary.json"
atomic_write(summary_path, json.dumps(report, indent=2, ensure_ascii=True) + "\n")
manifest = {
    "schema": "tfg.control-center-graphical-evidence.v1",
    "status": report["status"],
    "complete": report["complete"],
    "log_dir": str(log_dir),
    "stable_manifest": str(stable_manifest),
    "summary": artifact(summary_path),
    "visual_render_png": render_artifacts["visual_render_png"],
    "visual_render_pixels": render_artifacts["visual_render_pixels"],
}
manifest_payload = json.dumps(manifest, indent=2, ensure_ascii=True) + "\n"
atomic_write(stable_manifest, manifest_payload)
link_file = os.environ["GRAPHICAL_EVIDENCE_LINK_FILE"]
if link_file:
    atomic_write(Path(link_file), manifest_payload)
(log_dir / ".final_status").write_text(report["status"] + "\n", encoding="ascii")
PY
  if (( report_rc != 0 )); then
    final_rc=1
    log "FAIL: no se pudo generar summary.json (exit=$report_rc)"
  elif [[ "$(<"$log_dir/.final_status")" == "PASS" ]]; then
    rm -f "$log_dir/.final_status"
    log "PASS smoke_tfg_control_center_graphical"
  else
    rm -f "$log_dir/.final_status"
    final_rc=1
    log "FAIL smoke_tfg_control_center_graphical"
  fi
  exit "$final_rc"
}

handle_termination() {
  local signal_name="$1"
  local exit_code="$2"
  termination_signal="$signal_name"
  exit "$exit_code"
}

require_cmd curl
require_cmd python3
require_cmd bash
require_cmd ps
require_cmd ss
require_cmd xwininfo
[[ "$stop_timeout" =~ ^[1-9][0-9]*$ ]] || \
  fail "TFG_CONTROL_CENTER_GRAPHICAL_STOP_TIMEOUT debe ser un entero positivo."

if [[ -z "${DISPLAY:-}" && -z "${WAYLAND_DISPLAY:-}" ]]; then
  fail "No hay DISPLAY/WAYLAND_DISPLAY. Ejecuta este smoke desde la sesion grafica GNOME."
fi

cd "$repo_root"

if ss -ltn 2>/dev/null | grep -q ":${port} "; then
  fail "Puerto $port ocupado. Exporta TFG_CONTROL_CENTER_GRAPHICAL_PORT para usar otro."
fi

publish_incomplete_marker
trap finalize EXIT
trap 'handle_termination HUP 129' HUP
trap 'handle_termination INT 130' INT
trap 'handle_termination TERM 143' TERM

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
record_check "control_center_ready" "PASS"

curl -fsS "$api_base/state" >"$log_dir/state_initial.json"
display_available="$(json_get 'str(d.get("display", {}).get("available", False)).lower()' <"$log_dir/state_initial.json")"
[[ "$display_available" == "true" ]] || fail "El Centro no detecta sesion grafica disponible."
record_check "display_available" "PASS"
log "Sesion grafica OK"

post_json "runtime-config" \
  '{"ros_domain_id":"42","rmw_implementation":"rmw_cyclonedds_cpp","ros_localhost_only":"1","target_mode":"SIMULATION"}' \
  "$log_dir/runtime_config.json"
record_check "runtime_configured" "PASS"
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
record_check "simulation_ready" "PASS"

sleep 8
ps -ef | grep -E 'gzclient|rviz2.*voice_nav2_sim_demo' | grep -v grep >"$log_dir/visual_processes.txt" || true
grep -q 'gzclient' "$log_dir/visual_processes.txt" || fail "No se detecto gzclient abierto."
grep -q 'rviz2' "$log_dir/visual_processes.txt" || fail "No se detecto RViz2 abierto."
record_check "visualizers_detected" "PASS"
log "Visualizadores nativos detectados"

if ! wait_for_visual_windows; then
  fail "No se detectaron ventanas visibles de Gazebo y RViz2. Revisa $log_dir/visual_windows.txt"
fi
record_check "visual_windows_detected" "PASS"
log "Ventanas nativas de Gazebo y RViz2 detectadas"

if ! capture_visual_render; then
  fail "No se pudo verificar una captura grafica no blanca. Revisa $log_dir/visual-render-pixels.json"
fi
record_check "visual_render_captured" "PASS"
log "Captura grafica y muestreo de pixeles verificados"

curl -fsS -X POST "$api_base/emergency-stop" >"$log_dir/emergency_stop.json"
emergency_operation="$(json_get 'd.get("state", {}).get("operation")' <"$log_dir/emergency_stop.json")"
emergency_status="$(json_get 'd.get("state", {}).get("status")' <"$log_dir/emergency_stop.json")"
[[ "$emergency_operation" == "emergency_stop" ]] || \
  fail "La parada roja no dejo operation=emergency_stop."
[[ "$emergency_status" == "blocked" ]] || \
  fail "La parada roja no dejo status=blocked."
write_verified_stop_evidence "emergency_stop_verified" "$log_dir/emergency_stop.json"
record_check "emergency_stop_verified" "PASS"
log "Parada roja confirmada por el Centro de Control"
curl -fsS -X POST "$api_base/stop" >"$log_dir/stop_after_emergency.json"
stop_mode="$(json_get 'd.get("mode")' <"$log_dir/stop_after_emergency.json")"
stop_operation="$(json_get 'd.get("operation")' <"$log_dir/stop_after_emergency.json")"
[[ "$stop_mode" == "IDLE" && "$stop_operation" == "idle" ]] || \
  fail "El cierre posterior a emergencia no devolvio IDLE/idle."
write_verified_stop_evidence "runtime_stop_verified" "$log_dir/stop_after_emergency.json"
record_check "runtime_stop_verified" "PASS"
log "Cierre operativo posterior a emergencia confirmado"
residual=""
if ! wait_no_visual_residuals; then
  printf '%s\n' "$residual" >"$log_dir/residual_processes.txt"
  fail "Quedaron procesos residuales. Revisa $log_dir/residual_processes.txt"
fi
record_check "zero_visual_residuals" "PASS"
log "Cierre grafico sin residuos confirmado"

run_completed="true"
