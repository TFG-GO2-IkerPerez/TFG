#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

case "${1:-}" in
  "") ;;
  -h|--help)
    cat <<'EOF'
Uso: ./scripts/clean_repo.sh

Elimina solo caches regenerables del checkout: __pycache__, caches de pytest,
mypy/ruff/pre-commit local y bytecode Python. No borra modelos, datasets,
evidencias, entornos virtuales, build/install de ROS ni archivos versionados.
EOF
    exit 0
    ;;
  *)
    printf 'Argumento no reconocido: %s\n' "$1" >&2
    exit 2
    ;;
esac

find "$repo_root" \
  \( -type d \( -name "__pycache__" -o -name ".pytest_cache" -o -name ".mypy_cache" -o -name ".ruff_cache" \) \) -prune -exec rm -rf {} +

rm -rf "$repo_root/var/cache/pre-commit"

find "$repo_root" -type f \( -name "*.pyc" -o -name "*.pyo" -o -name "*.pyd" \) -delete

echo "Caches y artefactos temporales eliminados."
