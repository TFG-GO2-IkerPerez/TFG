#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
manifest_path="$repo_root/config/lab/go2_real_adapter_contract.json"
label="go2-readonly"
topics_file="${TFG_GO2_TOPICS_FILE:-}"
selected_file="${TFG_GO2_SELECTED_TOPICS_FILE:-$repo_root/var/go2_lab_safe/readonly_topics_latest.txt}"
dry_run="no"
tmp_topics=""

usage() {
  cat <<EOF
Uso:
  ./scripts/record_go2_lab_observability.sh [opciones]

Opciones:
  --label NOMBRE       Etiqueta rosbag2. Default: $label
  --topics-file RUTA   Usa snapshot de ros2 topic list en vez de consultar DDS.
  --dry-run            Muestra seleccion sin iniciar rosbag2.
  -h, --help           Muestra esta ayuda.

Garantia:
  Solo selecciona observed_read_only_topics del manifiesto Go2 protegido.
  Nunca graba candidatos de control ni publica comandos.
EOF
}

cleanup() {
  if [[ -n "$tmp_topics" && -f "$tmp_topics" ]]; then
    rm -f "$tmp_topics"
  fi
}
trap cleanup EXIT

while [[ $# -gt 0 ]]; do
  case "$1" in
    --label)
      label="${2:?Falta etiqueta}"
      shift 2
      ;;
    --topics-file)
      topics_file="${2:?Falta ruta de topics}"
      shift 2
      ;;
    --dry-run)
      dry_run="yes"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Argumento no reconocido: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

python_bin="${PYTHON:-$repo_root/.venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then
  python_bin="python3"
fi

mkdir -p "$(dirname "$selected_file")"

if [[ -z "$topics_file" ]]; then
  # shellcheck disable=SC1091
  source "$repo_root/scripts/source_unitree_go2_env.sh"
  unset ROS_LOCALHOST_ONLY
  export RMW_IMPLEMENTATION=rmw_cyclonedds_cpp
  tmp_topics="$(mktemp "${TMPDIR:-/tmp}/tfg-go2-topics.XXXXXX")"
  topics_file="$tmp_topics"
  if ! timeout -s INT -k 2 8 ros2 topic list >"$topics_file" 2>/dev/null; then
    echo "[FAIL] ros2 topic list no devolvio datos. Usa --topics-file para auditar un snapshot." >&2
    exit 1
  fi
fi

if [[ ! -s "$topics_file" ]]; then
  echo "[FAIL] Snapshot de topics vacio: $topics_file" >&2
  exit 1
fi

"$python_bin" - "$manifest_path" "$topics_file" "$selected_file" <<'PY'
from __future__ import annotations

import json
import sys
from pathlib import Path


manifest = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
visible = set(Path(sys.argv[2]).read_text(encoding="utf-8").splitlines())
selected_path = Path(sys.argv[3])
readonly = manifest["observed_read_only_topics"]
control = set(manifest["control_candidates_pending_validation"])

if set(readonly) & control:
    raise SystemExit("[FAIL] El manifiesto mezcla lectura y candidatos de control.")

selected = [topic for topic in readonly if topic in visible]
if not selected:
    raise SystemExit("[FAIL] No hay topics Go2 de solo lectura visibles.")

selected_path.write_text("\n".join(selected) + "\n", encoding="utf-8")
PY

mapfile -t selected_topics <"$selected_file"
printf '[INFO] Topics Go2 de solo lectura seleccionados:\n'
printf '  %s\n' "${selected_topics[@]}"
printf '[INFO] Lista persistida: %s\n' "$selected_file"

if [[ "$dry_run" == "yes" ]]; then
  printf '[PASS] Dry-run Go2 observabilidad: no se inicia rosbag2 y no se publica control.\n'
  exit 0
fi

printf '[INFO] Iniciando rosbag2. Deten con Ctrl+C cuando termine la captura.\n'
"$repo_root/scripts/rosbag_record.sh" --label "$label" "${selected_topics[@]}"
