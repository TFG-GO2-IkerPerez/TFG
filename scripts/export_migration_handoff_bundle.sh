#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
timestamp="$(date '+%Y%m%d-%H%M%S')"
include_private="false"
output_root="$repo_root/var/migration/handoff"

usage() {
  cat <<EOF
Uso:
  ./scripts/export_migration_handoff_bundle.sh [opciones]

Opciones:
  --include-private   Incluye documentos de privado/ en el paquete local ignorado por Git.
  --output DIR        Directorio base de salida. Default: var/migration/handoff.
  -h, --help          Muestra esta ayuda.

Contrato:
  - No instala dependencias.
  - No ejecuta ROS ni publica movimiento.
  - No copia .env, build/, install/, log/ ni caches.
  - El resultado queda bajo var/migration/, ignorado por Git.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --include-private)
      include_private="true"
      shift
      ;;
    --output)
      [[ $# -ge 2 ]] || { echo "Falta valor para --output" >&2; exit 2; }
      output_root="$2"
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

bundle_dir="$output_root/$timestamp"
staging="$bundle_dir/staging"
mkdir -p "$staging/public" "$staging/git" "$staging/generated"

copy_if_exists() {
  local source_path="$1"
  local dest_root="$2"
  if [[ -e "$source_path" ]]; then
    mkdir -p "$dest_root/$(dirname "$source_path")"
    cp -a "$source_path" "$dest_root/$source_path"
  fi
}

./scripts/export_ubuntu_migration_manifest.sh --no-status --output "$staging/generated/migration_manifest.json" >/dev/null
python3 -m json.tool "$staging/generated/migration_manifest.json" >/dev/null

git status --short --branch >"$staging/git/status_short_branch.txt"
git rev-parse --short HEAD >"$staging/git/head.txt"
git branch --show-current >"$staging/git/branch.txt"
git remote -v >"$staging/git/remotes.txt" 2>/dev/null || true
git log --oneline --decorate -n 30 >"$staging/git/recent_commits.txt" 2>/dev/null || true

public_paths=(
  "README.md"
  "base fria/README.md"
  "scripts/README.md"
  "docs/status/CURRENT_STATUS.md"
  "docs/status/NEXT_STEPS.md"
  "docs/status/04_roadmap_fases.md"
  "docs/status/09_reality_checkpoint_2026-06-26.md"
  "docs/operations/13_Migracion_portatil_ubuntu_nuevo.md"
  "docs/operations/11_protocolo_laboratorio_fisico.md"
  "docs/architecture/06_Percepcion_sim_to_real.md"
  "docs/architecture/09_scan_first_gate.md"
  "docs/usuario/36_Centro_Control_TFG.md"
  "docs/usuario/37_Supergrafo_HRI_y_utilidades_simulacion.md"
)

for path in "${public_paths[@]}"; do
  copy_if_exists "$path" "$staging/public"
done

if [[ "$include_private" == "true" ]]; then
  mkdir -p "$staging/private"
  private_paths=(
    "privado/00_NUEVO_AGENTE_START_HERE_2026-06-26.md"
    "privado/PROMPT_NUEVO_AGENTE_TFG.md"
    "privado/MIGRATION_COMMIT_PLAN_2026-06-26.md"
    "privado/GOAL_COMPLETION_AUDIT_2026-06-26.md"
    "privado/RUNBOOK_DIA_GO2_REAL.md"
    "privado/AGENT_HANDOFF_TFG_COMPLETO.md"
  )
  for path in "${private_paths[@]}"; do
    copy_if_exists "$path" "$staging/private"
  done
fi

cat >"$staging/README_HANDOFF_BUNDLE.md" <<EOF
# TFG migration handoff bundle

Generated: $timestamp
Repository: $repo_root
Include private: $include_private

## How to use

1. Read generated/migration_manifest.json.
2. Read git/status_short_branch.txt before assuming the branch is clean.
3. Read public/docs/status/09_reality_checkpoint_2026-06-26.md.
4. Read public/docs/operations/13_Migracion_portatil_ubuntu_nuevo.md.
5. If private files are included, read private/privado/00_NUEVO_AGENTE_START_HERE_2026-06-26.md first.

This bundle is evidence/context only. Do not copy build/, install/, log/, var/ or .env into the new host.
EOF

archive="$bundle_dir/tfg_migration_handoff_${timestamp}.tar.gz"
tar -C "$staging" -czf "$archive" .

cat >"$bundle_dir/summary.txt" <<EOF
Bundle: $archive
Staging: $staging
Include private: $include_private
Git status: $staging/git/status_short_branch.txt
Manifest: $staging/generated/migration_manifest.json
EOF

printf 'Bundle creado: %s\n' "$archive"
printf 'Resumen: %s\n' "$bundle_dir/summary.txt"
