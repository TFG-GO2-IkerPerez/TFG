#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source_dir="$repo_root/base fria"
target_dir="${TFG_BASE_FRIA_TARGET:-$HOME/TFG/base fria}"

if [[ ! -d "$source_dir" ]]; then
  echo "No existe la base fria versionada: $source_dir" >&2
  exit 1
fi

mkdir -p "$target_dir"
install -m 0755 "$source_dir/00-preparar-acceso.sh" "$target_dir/00-preparar-acceso.sh"
install -m 0755 "$source_dir/01-instalar-stack-tfg.sh" "$target_dir/01-instalar-stack-tfg.sh"
install -m 0755 "$source_dir/tfg-cold-ssh.sh" "$target_dir/tfg-cold-ssh.sh"
install -m 0755 "$source_dir/tfg-cold-start-v2.sh" "$target_dir/tfg-cold-start-v2.sh"
install -m 0644 "$source_dir/README.md" "$target_dir/README.md"

cat <<EOF
[PASS] Base fria exportada
Origen:  $source_dir
Destino: $target_dir
EOF
