#!/usr/bin/env bash
set -euo pipefail

archive=""
latest_dir=""
expect_private="false"

usage() {
  cat <<EOF
Uso:
  ./scripts/verify_migration_handoff_bundle.sh ARCHIVE.tar.gz
  ./scripts/verify_migration_handoff_bundle.sh --latest DIR [--expect-private]

Opciones:
  --latest DIR       Busca el ultimo tfg_migration_handoff_*.tar.gz bajo DIR.
  --expect-private   Exige handoff privado dentro del bundle.
  -h, --help         Muestra esta ayuda.

Contrato:
  - No instala dependencias.
  - No toca ROS ni robot.
  - Solo extrae el bundle en un directorio temporal para validar estructura.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --latest)
      [[ $# -ge 2 ]] || { echo "Falta valor para --latest" >&2; exit 2; }
      latest_dir="$2"
      shift 2
      ;;
    --expect-private)
      expect_private="true"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    --*)
      echo "Opcion no soportada: $1" >&2
      usage >&2
      exit 2
      ;;
    *)
      if [[ -n "$archive" ]]; then
        echo "Solo se acepta un archivo archive" >&2
        usage >&2
        exit 2
      fi
      archive="$1"
      shift
      ;;
  esac
done

if [[ -n "$latest_dir" ]]; then
  [[ -d "$latest_dir" ]] || { echo "No existe directorio: $latest_dir" >&2; exit 1; }
  archive="$(find "$latest_dir" -type f -name 'tfg_migration_handoff_*.tar.gz' -printf '%T@ %p\n' | sort -nr | awk 'NR==1 {print $2}')"
fi

[[ -n "$archive" ]] || { echo "Falta ARCHIVE.tar.gz o --latest DIR" >&2; usage >&2; exit 2; }
[[ -f "$archive" ]] || { echo "No existe archive: $archive" >&2; exit 1; }

tmpdir="$(mktemp -d)"
cleanup() {
  rm -rf "$tmpdir"
}
trap cleanup EXIT

listing="$tmpdir/listing.txt"
tar -tzf "$archive" >"$listing"

deny_pattern='(^|/)(\.git/|\.env$|compose/\.env$|build/|install/|log/|var/)'
if grep -Eq "$deny_pattern" "$listing"; then
  echo "Bundle contiene rutas prohibidas:" >&2
  grep -E "$deny_pattern" "$listing" >&2
  exit 1
fi

tar -xzf "$archive" -C "$tmpdir"

required=(
  "README_HANDOFF_BUNDLE.md"
  "generated/migration_manifest.json"
  "git/status_short_branch.txt"
  "git/head.txt"
  "git/branch.txt"
  "public/docs/status/09_reality_checkpoint_2026-06-26.md"
  "public/docs/operations/13_Migracion_portatil_ubuntu_nuevo.md"
)

for path in "${required[@]}"; do
  if [[ ! -s "$tmpdir/$path" ]]; then
    echo "Falta archivo requerido o esta vacio: $path" >&2
    exit 1
  fi
done

python3 -m json.tool "$tmpdir/generated/migration_manifest.json" >/dev/null

if [[ "$expect_private" == "true" ]]; then
  private_required=(
    "private/privado/00_NUEVO_AGENTE_START_HERE_2026-06-26.md"
    "private/privado/PROMPT_NUEVO_AGENTE_TFG.md"
    "private/privado/GOAL_COMPLETION_AUDIT_2026-06-26.md"
  )
  for path in "${private_required[@]}"; do
    if [[ ! -s "$tmpdir/$path" ]]; then
      echo "Falta archivo privado requerido o esta vacio: $path" >&2
      exit 1
    fi
  done
fi

manifest_schema="$(python3 - <<'PY' "$tmpdir/generated/migration_manifest.json"
import json
import sys
from pathlib import Path
payload = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
print(payload.get('schema', ''))
PY
)"

if [[ -z "$manifest_schema" ]]; then
  echo "El manifiesto no declara schema" >&2
  exit 1
fi

printf '[PASS] Bundle valido: %s\n' "$archive"
printf '[PASS] Manifest schema: %s\n' "$manifest_schema"
printf '[PASS] Private expected: %s\n' "$expect_private"
