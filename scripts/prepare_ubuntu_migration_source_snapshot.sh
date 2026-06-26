#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
timestamp="$(date '+%Y%m%d-%H%M%S')"
output_dir="$repo_root/var/migration/source-snapshot/$timestamp"
include_private="true"
step_timeout="${TFG_MIGRATION_STEP_TIMEOUT:-180}"

usage() {
  cat <<EOF
Uso:
  ./scripts/prepare_ubuntu_migration_source_snapshot.sh [opciones]

Opciones:
  --output DIR            Directorio de salida. Default: var/migration/source-snapshot/<timestamp>.
  --public-only           No incluir documentos privados en el bundle de handoff.
  --step-timeout SEG      Timeout para readiness corto. Default: $step_timeout.
  -h, --help              Muestra esta ayuda.

Contrato:
  - No instala dependencias.
  - No ejecuta ROS ni publica movimiento.
  - No toca robot real.
  - No copia build/, install/, log/, .env ni caches como fuente de verdad.
  - La salida queda bajo var/migration/, ignorada por Git.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --output)
      [[ $# -ge 2 ]] || { echo "Falta valor para --output" >&2; exit 2; }
      output_dir="$2"
      shift 2
      ;;
    --public-only)
      include_private="false"
      shift
      ;;
    --step-timeout)
      [[ $# -ge 2 ]] || { echo "Falta valor para --step-timeout" >&2; exit 2; }
      step_timeout="$2"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Opcion no soportada: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

cd "$repo_root"
mkdir -p "$output_dir/logs"

source_manifest="$output_dir/source_manifest.json"
readiness_dir="$output_dir/readiness"
handoff_dir="$output_dir/handoff_bundle"
wip_dir="$output_dir/git_wip"
summary_json="$output_dir/summary.json"
readme="$output_dir/README_NEXT_HOST.md"
archive_path="$(dirname "$output_dir")/tfg_source_migration_snapshot_${timestamp}.tar.gz"

echo "[INFO] Snapshot fuente: $output_dir"

./scripts/export_ubuntu_migration_manifest.sh --no-status --output "$source_manifest" >"$output_dir/logs/export_manifest.log" 2>&1
python3 -m json.tool "$source_manifest" >/dev/null

git status --short --branch >"$output_dir/git_status_short_branch.txt"
git rev-parse --short HEAD >"$output_dir/git_head_short.txt"
git branch --show-current >"$output_dir/git_branch.txt"

mkdir -p "$wip_dir"
git diff --binary HEAD >"$wip_dir/tracked_changes.patch"
git ls-files --others --exclude-standard -z >"$wip_dir/untracked_files.zlist"
python3 - <<'PY' "$wip_dir/untracked_files.zlist" "$wip_dir/untracked_files.txt"
from pathlib import Path
import sys
raw = Path(sys.argv[1]).read_bytes()
items = [part.decode('utf-8', errors='replace') for part in raw.split(b'\0') if part]
Path(sys.argv[2]).write_text(''.join(f'{item}\n' for item in items), encoding='utf-8')
PY
if [[ -s "$wip_dir/untracked_files.zlist" ]]; then
  tar -C "$repo_root" --null -T "$wip_dir/untracked_files.zlist" -czf "$wip_dir/untracked_files.tar.gz"
else
  : >"$wip_dir/untracked_files.tar.gz.empty"
fi

bundle_args=(--output "$handoff_dir")
verify_args=(--latest "$handoff_dir")
if [[ "$include_private" == "true" ]]; then
  bundle_args=(--include-private "${bundle_args[@]}")
  verify_args=("${verify_args[@]}" --expect-private)
fi

./scripts/export_migration_handoff_bundle.sh "${bundle_args[@]}" >"$output_dir/logs/export_handoff_bundle.log" 2>&1
./scripts/verify_migration_handoff_bundle.sh "${verify_args[@]}" >"$output_dir/logs/verify_handoff_bundle.log" 2>&1

set +e
./scripts/validate_migration_readiness.sh \
  --source-host \
  --allow-dirty \
  --step-timeout "$step_timeout" \
  --output "$readiness_dir" >"$output_dir/logs/source_readiness.log" 2>&1
readiness_rc=$?
set -e

if [[ "$readiness_rc" -ne 0 && "$readiness_rc" -ne 2 ]]; then
  echo "[FAIL] validate_migration_readiness fallo con rc=$readiness_rc" >&2
  tail -80 "$output_dir/logs/source_readiness.log" >&2 || true
  exit "$readiness_rc"
fi

readiness_status="unknown"
if [[ -f "$readiness_dir/summary.json" ]]; then
  readiness_status="$(python3 - <<'PY' "$readiness_dir/summary.json"
import json
import sys
from pathlib import Path
print(json.loads(Path(sys.argv[1]).read_text(encoding='utf-8')).get('overall_status', 'unknown'))
PY
)"
fi

python3 - <<'PY' "$readme" "$timestamp" "$repo_root" "$include_private" "$readiness_status"
from pathlib import Path
import sys
readme = Path(sys.argv[1])
timestamp, repo_root, include_private, readiness_status = sys.argv[2:6]
readme.write_text(f"""# TFG source migration snapshot

Generated: {timestamp}
Source repo: {repo_root}
Include private: {include_private}
Readiness status: {readiness_status}

## Files

- source_manifest.json: manifiesto del host origen.
- handoff_bundle/: bundle de contexto verificable.
- readiness/: gate corto de migracion en host origen.
- git_status_short_branch.txt: estado Git al generar snapshot.
- git_wip/tracked_changes.patch: parche binario de cambios tracked frente a HEAD.
- git_wip/untracked_files.txt: lista de archivos untracked no ignorados.
- git_wip/untracked_files.tar.gz: contenido de esos untracked si existen.
- tfg_source_migration_snapshot_<timestamp>.tar.gz: archivo transportable generado junto a la carpeta snapshot.

## On the new RTX laptop

After installing Ubuntu 22.04 native, cloning the exact branch and running cold/bootstrap scripts:

```bash
cd ~/TFG/TFG
./scripts/accept_ubuntu_migration_target.sh \\
  --source-snapshot /ruta/tfg_source_migration_snapshot_<timestamp>.tar.gz \\
  --step-timeout 1200
```

Do not copy build/, install/, log/, var/ or .env from the old host as source of truth.
Preferred path: code travels through commit/push. Recovery path: git_wip/ contains tracked patch and untracked files for a controlled handoff if the branch was still dirty.
""", encoding="utf-8")
PY
python3 - <<'PY' "$summary_json" "$output_dir" "$source_manifest" "$readiness_dir" "$handoff_dir" "$include_private" "$readiness_status" "$readiness_rc" "$archive_path"
import json
import sys
from pathlib import Path
payload = {
    "schema": "tfg.source_migration_snapshot.v1",
    "snapshot_dir": sys.argv[2],
    "source_manifest": sys.argv[3],
    "readiness_dir": sys.argv[4],
    "handoff_dir": sys.argv[5],
    "git_wip_dir": str(Path(sys.argv[2]) / "git_wip"),
    "include_private": sys.argv[6].lower() == "true",
    "readiness_status": sys.argv[7],
    "readiness_returncode": int(sys.argv[8]),
    "archive_path": sys.argv[9],
}
Path(sys.argv[1]).write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
PY

snapshot_parent="$(cd "$(dirname "$output_dir")" && pwd)"
snapshot_name="$(basename "$output_dir")"
tar -C "$snapshot_parent" -czf "$archive_path" "$snapshot_name"

printf '[PASS] Source snapshot preparado: %s\n' "$output_dir"
printf '[INFO] Readiness status: %s (rc=%s)\n' "$readiness_status" "$readiness_rc"
printf '[INFO] Siguiente host: %s\n' "$readme"
printf '[INFO] Archivo transportable: %s\n' "$archive_path"
