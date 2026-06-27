#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
timestamp="$(date '+%Y%m%d-%H%M%S')"
source_manifest=""
source_snapshot=""
output_dir="$repo_root/var/migration/target-acceptance/$timestamp"
step_timeout="${TFG_MIGRATION_STEP_TIMEOUT:-1200}"
quick="false"
rehearsal_source_host="false"
expected_gpu_regex="${TFG_EXPECTED_GPU_REGEX:-RTX 4060|GeForce RTX 4060|NVIDIA RTX 4060}"
min_gpu_memory_mib="${TFG_MIN_GPU_MEMORY_MIB:-7000}"

usage() {
  cat <<EOF
Uso:
  ./scripts/accept_ubuntu_migration_target.sh --source-manifest SOURCE.json [opciones]
  ./scripts/accept_ubuntu_migration_target.sh --source-snapshot SNAPSHOT.tar.gz [opciones]

Opciones:
  --source-manifest FILE    Manifiesto generado en el host viejo.
  --source-snapshot FILE    Snapshot fuente transportable generado por prepare_ubuntu_migration_source_snapshot.sh.
  --output DIR              Directorio de evidencia. Default: var/migration/target-acceptance/<timestamp>.
  --quick                   No ejecuta gates largos; util para depurar instalacion inicial.
  --step-timeout SEG        Timeout por paso. Default: $step_timeout.
  --rehearsal-source-host   Ensayo en el host viejo: no exige RTX y permite worktree sucio.
  --expected-gpu-regex REGEX Regex esperada para GPU. Default: $expected_gpu_regex.
  --min-gpu-memory-mib N    VRAM minima. Default: $min_gpu_memory_mib.
  -h, --help                Muestra esta ayuda.

Contrato:
  - No instala dependencias.
  - No toca robot real.
  - No publica movimiento.
  - En modo normal exige mismo remoto/rama/commit y host RTX valido.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --source-manifest)
      [[ $# -ge 2 ]] || { echo "Falta valor para --source-manifest" >&2; exit 2; }
      source_manifest="$2"
      shift 2
      ;;
    --source-snapshot)
      [[ $# -ge 2 ]] || { echo "Falta valor para --source-snapshot" >&2; exit 2; }
      source_snapshot="$2"
      shift 2
      ;;
    --output)
      [[ $# -ge 2 ]] || { echo "Falta valor para --output" >&2; exit 2; }
      output_dir="$2"
      shift 2
      ;;
    --quick)
      quick="true"
      shift
      ;;
    --step-timeout)
      [[ $# -ge 2 ]] || { echo "Falta valor para --step-timeout" >&2; exit 2; }
      step_timeout="$2"
      shift 2
      ;;
    --rehearsal-source-host)
      rehearsal_source_host="true"
      shift
      ;;
    --expected-gpu-regex)
      [[ $# -ge 2 ]] || { echo "Falta valor para --expected-gpu-regex" >&2; exit 2; }
      expected_gpu_regex="$2"
      shift 2
      ;;
    --min-gpu-memory-mib)
      [[ $# -ge 2 ]] || { echo "Falta valor para --min-gpu-memory-mib" >&2; exit 2; }
      min_gpu_memory_mib="$2"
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

if [[ -n "$source_manifest" && -n "$source_snapshot" ]]; then
  echo "Usa --source-manifest o --source-snapshot, no ambos" >&2
  exit 2
fi
[[ -n "$source_manifest" || -n "$source_snapshot" ]] || { echo "Falta --source-manifest o --source-snapshot" >&2; usage >&2; exit 2; }
if [[ -n "$source_manifest" ]]; then
  [[ -f "$source_manifest" ]] || { echo "No existe source manifest: $source_manifest" >&2; exit 1; }
  source_manifest="$(cd "$(dirname "$source_manifest")" && pwd)/$(basename "$source_manifest")"
fi
if [[ -n "$source_snapshot" ]]; then
  [[ -f "$source_snapshot" ]] || { echo "No existe source snapshot: $source_snapshot" >&2; exit 1; }
  source_snapshot="$(cd "$(dirname "$source_snapshot")" && pwd)/$(basename "$source_snapshot")"
fi

cd "$repo_root"
mkdir -p "$output_dir/logs"

target_manifest="$output_dir/target_manifest.json"
compare_log="$output_dir/logs/compare_manifests.log"
readiness_dir="$output_dir/readiness"
summary_json="$output_dir/summary.json"
readme="$output_dir/README_ACCEPTANCE.md"
extracted_snapshot_dir="$output_dir/source_snapshot_extracted"

echo "[INFO] Target acceptance: $output_dir"

if [[ -n "$source_snapshot" ]]; then
  mkdir -p "$extracted_snapshot_dir"
  tar -tzf "$source_snapshot" >"$output_dir/logs/source_snapshot_listing.txt"
  if grep -Eq '(^|/)(\.git/|\.env$|compose/\.env$|build/|install/|log/|var/)' "$output_dir/logs/source_snapshot_listing.txt"; then
    echo "[FAIL] Source snapshot contiene rutas prohibidas" >&2
    grep -E '(^|/)(\.git/|\.env$|compose/\.env$|build/|install/|log/|var/)' "$output_dir/logs/source_snapshot_listing.txt" >&2
    exit 1
  fi
  tar -xzf "$source_snapshot" -C "$extracted_snapshot_dir"
  snapshot_summary="$(find "$extracted_snapshot_dir" -mindepth 2 -maxdepth 2 -type f -name summary.json | head -n 1)"
  [[ -n "$snapshot_summary" ]] || { echo "[FAIL] No se encontro summary.json principal en el snapshot" >&2; exit 1; }
  python3 - <<'PY' "$snapshot_summary"
import json
import sys
from pathlib import Path
payload = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
if payload.get('schema') != 'tfg.source_migration_snapshot.v1':
    raise SystemExit(f"schema snapshot inesperado: {payload.get('schema')!r}")
PY
  source_manifest="$(find "$extracted_snapshot_dir" -maxdepth 3 -type f -name source_manifest.json | head -n 1)"
  [[ -n "$source_manifest" ]] || { echo "[FAIL] No se encontro source_manifest.json en el snapshot" >&2; exit 1; }
  [[ -s "$(dirname "$source_manifest")/README_NEXT_HOST.md" ]] || { echo "[FAIL] No se encontro README_NEXT_HOST.md junto al source_manifest" >&2; exit 1; }
  python3 -m json.tool "$source_manifest" >/dev/null
fi

./scripts/export_ubuntu_migration_manifest.sh --no-status --output "$target_manifest" >"$output_dir/logs/export_target_manifest.log" 2>&1
python3 -m json.tool "$target_manifest" >/dev/null

compare_args=(--source "$source_manifest" --target "$target_manifest" --expected-gpu-regex "$expected_gpu_regex" --min-gpu-memory-mib "$min_gpu_memory_mib")
if [[ "$rehearsal_source_host" == "true" ]]; then
  compare_args=("${compare_args[@]}" --source-host --allow-dirty-target)
else
  compare_args=("${compare_args[@]}" --target-host)
fi

set +e
./scripts/compare_ubuntu_migration_manifests.sh "${compare_args[@]}" >"$compare_log" 2>&1
compare_rc=$?
set -e

if [[ "$compare_rc" -ne 0 ]]; then
  if [[ "$rehearsal_source_host" == "true" && "$compare_rc" -eq 2 ]]; then
    echo "[WARN] Comparacion rehearsal con warnings permitidos"
  else
    echo "[FAIL] Comparacion source-target fallo con rc=$compare_rc" >&2
    tail -120 "$compare_log" >&2 || true
    exit "$compare_rc"
  fi
fi

readiness_args=(--step-timeout "$step_timeout" --output "$readiness_dir")
if [[ "$rehearsal_source_host" == "true" ]]; then
  readiness_args=(--source-host --allow-dirty "${readiness_args[@]}")
else
  readiness_args=(--target-host "${readiness_args[@]}")
fi
if [[ "$quick" != "true" ]]; then
  readiness_args=("${readiness_args[@]}" --full)
fi

set +e
./scripts/validate_migration_readiness.sh "${readiness_args[@]}" >"$output_dir/logs/readiness.log" 2>&1
readiness_rc=$?
set -e

if [[ "$readiness_rc" -ne 0 ]]; then
  if [[ "$rehearsal_source_host" == "true" && "$readiness_rc" -eq 2 ]]; then
    echo "[WARN] Readiness rehearsal con WARN esperado"
  else
    echo "[FAIL] Readiness target fallo con rc=$readiness_rc" >&2
    tail -120 "$output_dir/logs/readiness.log" >&2 || true
    exit "$readiness_rc"
  fi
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

cat >"$readme" <<EOF
# TFG target acceptance

Source manifest: $source_manifest
Source snapshot: ${source_snapshot:-none}
Target manifest: $target_manifest
Rehearsal source-host: $rehearsal_source_host
Quick: $quick
Readiness status: $readiness_status

## Result interpretation

- Real RTX migration accepted only if this script exits 0 without rehearsal mode.
- Rehearsal mode is only for testing the flow on the old host.
- If compare fails, check remote, branch, commit, Ubuntu version or GPU profile.
- If readiness fails, inspect readiness/summary.md and logs/readiness.log.
EOF

python3 - <<'PY' "$summary_json" "$source_manifest" "${source_snapshot:-}" "$target_manifest" "$output_dir" "$compare_rc" "$readiness_rc" "$readiness_status" "$quick" "$rehearsal_source_host"
import json
import sys
from pathlib import Path
payload = {
    "schema": "tfg.target_migration_acceptance.v1",
    "source_manifest": sys.argv[2],
    "source_snapshot": sys.argv[3],
    "target_manifest": sys.argv[4],
    "output_dir": sys.argv[5],
    "compare_returncode": int(sys.argv[6]),
    "readiness_returncode": int(sys.argv[7]),
    "readiness_status": sys.argv[8],
    "quick": sys.argv[9].lower() == "true",
    "rehearsal_source_host": sys.argv[10].lower() == "true",
}
Path(sys.argv[1]).write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
PY

printf '[PASS] Target acceptance preparado: %s\n' "$output_dir"
printf '[INFO] Readiness status: %s (rc=%s)\n' "$readiness_status" "$readiness_rc"
