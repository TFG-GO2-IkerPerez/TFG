#!/usr/bin/env bash
set -euo pipefail

script_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
canonical_default="/home/tfgold/TFG/TFG"
if [[ -d "$canonical_default/.git" || -f "$canonical_default/.git" ]]; then
  repo_root="${TFG_CANONICAL_REPO_ROOT:-$canonical_default}"
else
  repo_root="${TFG_CANONICAL_REPO_ROOT:-$script_root}"
fi
campaign="${TFG_SEMANTIC_CAMPAIGN:-hri-qwen3-1.7b-v8}"
watch_seconds=""

usage() {
  cat <<'EOF'
Uso:
  ./scripts/monitor_tfg_background_jobs.sh [--watch SEGUNDOS]
  ./scripts/monitor_tfg_background_jobs.sh --follow-yolo
  ./scripts/monitor_tfg_background_jobs.sh --follow-yolo-validation

Opciones:
  --campaign NOMBRE  Campana semantica. Default: hri-qwen3-1.7b-v8
  --repo RUTA        Checkout canonico. Default: /home/tfgold/TFG/TFG
  --watch SEGUNDOS   Refresca el panel hasta Ctrl+C.
  --follow-yolo      Sigue el journal del preparador YOLO26.
  --follow-yolo-validation
                     Sigue la validacion CUDA/runtime pos-V8 de YOLO26.
  --once             Muestra una instantanea y termina.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --campaign)
      campaign="${2:?Falta nombre de campana}"
      shift 2
      ;;
    --repo)
      repo_root="${2:?Falta ruta canonica}"
      shift 2
      ;;
    --watch)
      watch_seconds="${2:?Faltan segundos}"
      shift 2
      ;;
    --follow-yolo)
      exec journalctl -u tfg-yolo26-prepare.service -f
      ;;
    --follow-yolo-validation)
      exec journalctl -u tfg-yolo26-runtime-validation.service -f
      ;;
    --once)
      watch_seconds=""
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      printf 'Argumento no reconocido: %s\n' "$1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

if [[ ! "$campaign" =~ ^[a-z0-9][a-z0-9._-]*$ ]]; then
  printf 'Campana no valida: %s\n' "$campaign" >&2
  exit 2
fi
if [[ -n "$watch_seconds" ]] && ! [[ "$watch_seconds" =~ ^[1-9][0-9]*$ ]]; then
  printf 'El intervalo debe ser un entero positivo.\n' >&2
  exit 2
fi
if [[ ! -x "$repo_root/scripts/semantic_training_campaign.sh" ]]; then
  printf 'Checkout canonico no valido: %s\n' "$repo_root" >&2
  exit 2
fi

unit_summary() {
  local unit="$1"
  systemctl show "$unit" \
    -p ActiveState -p SubState -p MainPID -p NRestarts -p Result \
    --no-pager 2>/dev/null \
    | paste -sd ' ' - \
    || printf 'unavailable'
}

unit_enabled() {
  systemctl is-enabled "$1" 2>/dev/null || printf 'unknown'
}

json_summary() {
  local path="$1"
  local filter="$2"
  if [[ -s "$path" ]] && command -v jq >/dev/null 2>&1; then
    jq -r "$filter" "$path" 2>/dev/null || printf 'invalid JSON: %s' "$path"
  else
    printf 'pending'
  fi
}

stage_progress() {
  local state_root="$1"
  local split="$2"
  local progress=""
  progress="$(find "$state_root/reports" -maxdepth 1 -type f \
    -name "*__${split}.progress.json" -print 2>/dev/null | sort | tail -n 1)"
  if [[ -z "$progress" || ! -s "$progress" ]]; then
    printf 'pending'
    return
  fi
  jq -r '
    (.completed // 0) as $done |
    (.total // 0) as $total |
    (.elapsed_seconds // 0) as $elapsed |
    (if $done > 0 and $total > $done
      then (($elapsed / $done) * ($total - $done))
      else 0
    end) as $eta |
    "\($done)/\($total) " +
    (if $total > 0 then "\((100 * $done / $total) | floor)%" else "0%" end) +
    " elapsed=\($elapsed | floor)s eta=\($eta | floor)s " +
    "complete=\(.complete // false) last=\(.last_case_id // "pending")"
  ' "$progress" 2>/dev/null || printf 'invalid progress: %s' "$progress"
}

matrix_summary() {
  local state_root="$1"
  local split="$2"
  local matrix="$state_root/matrix-${split}.json"
  if [[ ! -s "$matrix" ]]; then
    printf 'pending'
    return
  fi
  jq -r '
    (.selected_model // .provisional_leader // "pending") as $selected |
    ([.models[]? | select(.model == $selected)][0] // .models[0] // {}) as $entry |
    ($entry.report // {}) as $report |
    "ok=\(.ok // false) model=\($selected) " +
    "pass=\((10000 * ($report.pass_rate // 0)) | floor / 100)% " +
    "local=\($report.backend_counts.local_model // 0) " +
    "fallback=\($report.backend_counts.rules_fallback // 0) " +
    "unstable=\($report.unstable_cases // 0) " +
    "p95=\($report.latency_ms_p95 // "n/a")ms"
  ' "$matrix" 2>/dev/null || printf 'invalid matrix: %s' "$matrix"
}

render() {
  local state_root="$repo_root/var/semantic/campaigns/$campaign"
  local checkpoint=""
  checkpoint="$(
    cd "$repo_root"
    TFG_SEMANTIC_CAMPAIGN="$campaign" \
      ./scripts/semantic_training_campaign.sh checkpoints 2>/dev/null || true
  )"

  if [[ -t 1 && -n "$watch_seconds" ]]; then
    printf '\033[2J\033[H'
  fi
  printf 'TFG background jobs - %s\n' "$(date --iso-8601=seconds)"
  printf 'Repository: %s\n\n' "$repo_root"

  printf 'SEMANTIC (%s)\n' "$campaign"
  printf '  evaluation service:%s\n' \
    "$(unit_summary "tfg-semantic-evaluation@${campaign}.service")"
  printf '  campaign service: %s\n' \
    "$(unit_summary "tfg-semantic-campaign@${campaign}.service")"
  printf '  release service:  %s\n' \
    "$(unit_summary "tfg-semantic-release@${campaign}.service")"
  if [[ -n "$checkpoint" ]] && command -v jq >/dev/null 2>&1; then
    printf '  training: %s\n' "$(
      jq -r '
        "status=\(.status // "unknown") step=\(.global_step // 0) " +
        "epoch=\((.epoch // 0) * 100 | floor / 100) " +
        "best_eval_loss=\(.best_eval_loss // "n/a")"
      ' <<<"$checkpoint" 2>/dev/null || printf '%s' "$checkpoint"
    )"
  else
    printf '  training: pending\n'
  fi
  printf '  campaign evidence: %s\n' "$(json_summary \
    "$state_root/campaign_manifest.json" \
    '"status=\(.status // "unknown") ok=\(.ok // false) error=\(.error // "none")"')"
  printf '  evaluation evidence:%s\n' "$(json_summary \
    "$state_root/evaluation-controller.json" \
    '"status=\(.status // "unknown") ok=\(.ok // false) model=\(.model // "pending") error=\(.error // "none")"')"
  printf '  release evidence:  %s\n\n' "$(json_summary \
    "$state_root/release-controller.json" \
    '"status=\(.status // "unknown") campaign=\(.campaign_status // "unknown") model=\(.selected_model // "pending") error=\(.error // "none")"')"
  printf '  DEV progress:      %s\n' "$(stage_progress "$state_root" dev)"
  printf '  DEV result:        %s\n' "$(matrix_summary "$state_root" dev)"
  printf '  HOLDOUT progress:  %s\n' "$(stage_progress "$state_root" test)"
  printf '  HOLDOUT result:    %s\n\n' "$(matrix_summary "$state_root" test)"

  printf 'YOLO26 PREPARATION\n'
  printf '  service: ready=%s enabled=%s %s\n' "$(json_summary \
    "$repo_root/.deps/perception/prepared-runtime.json" \
    '(.ok // false)')" \
    "$(unit_enabled tfg-yolo26-prepare.service)" \
    "$(unit_summary tfg-yolo26-prepare.service)"
  printf '  environment: %s\n' "$(json_summary \
    "$repo_root/.deps/perception/perception-env-lock.json" \
    '"ultralytics=\(.resolved.ultralytics // "missing") torch=\(.resolved.torch // "missing") isolated=\(.venv.system_site_packages == false)"')"
  printf '  CPU acceptance: %s\n' "$(json_summary \
    "$repo_root/.deps/perception/prepared-runtime.json" \
    '"ok=\(.ok // false) latency_ms=\(.execution.latency_ms // "pending") sha256=\((.weights.sha256 // "pending")[0:12])"')"
  if [[ -s "$repo_root/.deps/perception/yolo26n.pt" ]]; then
    printf '  weights: %s\n' "$(stat -c '%n %s bytes' "$repo_root/.deps/perception/yolo26n.pt")"
  else
    printf '  weights: pending\n'
  fi
  printf '  runtime service: enabled=%s %s\n' \
    "$(unit_enabled tfg-yolo26-runtime-validation.service)" \
    "$(unit_summary tfg-yolo26-runtime-validation.service)"
  printf '  runtime campaign: %s\n' "$(json_summary \
    "$repo_root/var/perception/yolo26-runtime-validation/controller.json" \
    '"status=\(.status // "pending") progress=\(.progress_percent // 0)% ok=\(.ok // false) custom=\(.custom_model.status // "pending") error=\(.error // "none")"')"
  printf '  CUDA acceptance: %s\n\n' "$(json_summary \
    "$repo_root/var/perception/yolo26-runtime-validation/gpu-runtime.json" \
    '"ok=\(.ok // false) device=\(.execution.device_name // "pending") p95=\(.execution.latency_ms_p95 // "pending")ms fps=\(.execution.fps // "pending") peak=\(.gpu.peak_reserved_mib // "pending")MiB"')"

  printf 'HOST\n'
  if command -v nvidia-smi >/dev/null 2>&1; then
    printf '  GPU: %s\n' "$(nvidia-smi \
      --query-gpu=memory.used,memory.free,temperature.gpu,utilization.gpu,power.draw \
      --format=csv,noheader 2>/dev/null || printf 'unavailable')"
  else
    printf '  GPU: unavailable\n'
  fi
  printf '  Disk: %s\n' "$(df -h --output=pcent,avail "$repo_root" | tail -1 | xargs)"
  printf '  RAM:  %s\n' "$(free -h | awk '/^Mem:/ {print $3 " used / " $2 ", " $7 " available"}')"
  printf '  Swap: %s\n' "$(free -h | awk '/^Swap:/ {print $3 " used / " $2}')"
  if systemctl list-unit-files ollama.service --no-legend 2>/dev/null | grep -q '^ollama.service'; then
    printf '  Ollama: %s\n' "$(systemctl show ollama.service \
      -p ActiveState -p NRestarts -p MemoryCurrent -p MemoryMax --no-pager \
      | paste -sd ' ' -)"
  fi
}

if [[ -z "$watch_seconds" ]]; then
  render
  exit 0
fi

while true; do
  render
  sleep "$watch_seconds"
done
