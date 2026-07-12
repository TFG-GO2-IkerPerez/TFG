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

Opciones:
  --campaign NOMBRE  Campana semantica. Default: hri-qwen3-1.7b-v8
  --repo RUTA        Checkout canonico. Default: /home/tfgold/TFG/TFG
  --watch SEGUNDOS   Refresca el panel hasta Ctrl+C.
  --follow-yolo      Sigue el journal del preparador YOLO26.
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

json_summary() {
  local path="$1"
  local filter="$2"
  if [[ -s "$path" ]] && command -v jq >/dev/null 2>&1; then
    jq -r "$filter" "$path" 2>/dev/null || printf 'invalid JSON: %s' "$path"
  else
    printf 'pending'
  fi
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

  printf 'SEMANTIC V8 (%s)\n' "$campaign"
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
  printf '  release evidence:  %s\n\n' "$(json_summary \
    "$state_root/release-controller.json" \
    '"status=\(.status // "unknown") campaign=\(.campaign_status // "unknown") model=\(.selected_model // "pending") error=\(.error // "none")"')"

  printf 'YOLO26 PREPARATION\n'
  printf '  service: %s\n' "$(unit_summary tfg-yolo26-prepare.service)"
  printf '  environment: %s\n' "$(json_summary \
    "$repo_root/.deps/perception/perception-env-lock.json" \
    '"ultralytics=\(.resolved.ultralytics // "missing") torch=\(.resolved.torch // "missing") isolated=\(.venv.system_site_packages == false)"')"
  printf '  CPU acceptance: %s\n' "$(json_summary \
    "$repo_root/.deps/perception/prepared-runtime.json" \
    '"ok=\(.ok // false) latency_ms=\(.execution.latency_ms // "pending") sha256=\((.weights.sha256 // "pending")[0:12])"')"
  if [[ -s "$repo_root/.deps/perception/yolo26n.pt" ]]; then
    printf '  weights: %s\n\n' "$(stat -c '%n %s bytes' "$repo_root/.deps/perception/yolo26n.pt")"
  else
    printf '  weights: pending\n\n'
  fi

  printf 'HOST\n'
  if command -v nvidia-smi >/dev/null 2>&1; then
    printf '  GPU: %s\n' "$(nvidia-smi \
      --query-gpu=memory.used,memory.free,temperature.gpu,utilization.gpu,power.draw \
      --format=csv,noheader 2>/dev/null || printf 'unavailable')"
  else
    printf '  GPU: unavailable\n'
  fi
  printf '  Disk: %s\n' "$(df -h --output=pcent,avail "$repo_root" | tail -1 | xargs)"
}

if [[ -z "$watch_seconds" ]]; then
  render
  exit 0
fi

while true; do
  render
  sleep "$watch_seconds"
done
