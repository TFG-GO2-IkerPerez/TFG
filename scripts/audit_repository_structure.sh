#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

required_files=(
  "scripts/README.md"
  "docs/governance/09_script_catalog_and_layout.md"
  "docs/governance/README.md"
)

for file in "${required_files[@]}"; do
  if [[ ! -s "$file" ]]; then
    echo "[FAIL] Falta artefacto de organizacion: $file" >&2
    exit 1
  fi
done

grep -Fq "Entry points publicos" scripts/README.md
grep -Fq "No mover scripts publicos sin wrapper" scripts/README.md
grep -Fq "ramas de trabajo: \`feat/*\`, \`docs/*\`, \`hotfix/*\`, \`release/*\`" docs/governance/09_script_catalog_and_layout.md
grep -Fq "Futura reorganizacion fisica" docs/governance/09_script_catalog_and_layout.md
grep -Fq "Catalogo y layout de scripts" docs/governance/README.md

bash "$repo_root/scripts/audit_script_syntax.sh"

script_count="$(find scripts -maxdepth 1 -type f | wc -l | tr -d ' ')"
if [[ "$script_count" -lt 20 ]]; then
  echo "[FAIL] Conteo de scripts inesperadamente bajo: $script_count" >&2
  exit 1
fi

printf '[PASS] estructura de repositorio auditada: %s scripts en scripts/\n' "$script_count"
