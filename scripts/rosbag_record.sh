#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
record_root="$repo_root/var/rosbags"
label="session"
record_all="false"
declare -a topics=()

usage() {
  cat <<EOF
Uso:
  ./scripts/rosbag_record.sh [--label nombre] [--all] [topico1 topico2 ...]

Opciones:
  --label VALOR  Etiqueta legible para la grabacion. Default: session
  --all          Graba todos los topicos visibles.

Ejemplos:
  ./scripts/rosbag_record.sh --label chatter /chatter
  ./scripts/rosbag_record.sh --label full-run --all
EOF
}

sanitize_label() {
  printf '%s' "$1" | tr '[:space:]/:' '---' | tr -cd '[:alnum:]_.-'
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --label)
      [[ $# -ge 2 ]] || { echo "Falta valor para --label" >&2; exit 1; }
      label="$2"
      shift 2
      ;;
    --all)
      record_all="true"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      topics+=("$1")
      shift
      ;;
  esac
done

if [[ "$record_all" != "true" && "${#topics[@]}" -eq 0 ]]; then
  echo "Debes indicar --all o al menos un topico." >&2
  usage >&2
  exit 1
fi

# shellcheck disable=SC1091
source "$repo_root/scripts/source_ros_env.sh"

mkdir -p "$record_root"
timestamp="$(date '+%Y%m%d-%H%M%S')"
safe_label="$(sanitize_label "$label")"
output_dir="$record_root/${timestamp}-${safe_label}"

printf '[INFO] Grabacion rosbag2\n'
printf '[INFO] Ruta: %s\n' "$output_dir"
printf '[INFO] RMW_IMPLEMENTATION=%s\n' "${RMW_IMPLEMENTATION:-}"

if [[ "$record_all" == "true" ]]; then
  exec ros2 bag record --output "$output_dir" --all
else
  exec ros2 bag record --output "$output_dir" "${topics[@]}"
fi
