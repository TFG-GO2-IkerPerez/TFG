#!/usr/bin/env bash
set -Eeuo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
python_bin="${PYTHON:-python3}"

if ! command -v "$python_bin" >/dev/null 2>&1; then
  printf '[FAIL] Python no disponible: %s\n' "$python_bin" >&2
  exit 1
fi

cd "$repo_root"
exec "$python_bin" "$repo_root/tools/export_lab_discovery_evidence.py" "$@"
