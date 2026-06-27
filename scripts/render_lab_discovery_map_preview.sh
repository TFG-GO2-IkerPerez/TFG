#!/usr/bin/env bash
set -Eeuo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
python_bin="${PYTHON:-}"

if [[ -z "$python_bin" ]]; then
  if [[ -x "$repo_root/.venv/bin/python" ]]; then
    python_bin="$repo_root/.venv/bin/python"
  else
    python_bin="python3"
  fi
fi

if ! command -v "$python_bin" >/dev/null 2>&1; then
  printf '[FAIL] Python no disponible: %s\n' "$python_bin" >&2
  exit 1
fi

cd "$repo_root"
exec "$python_bin" "$repo_root/tools/render_lab_discovery_map_preview.py" "$@"
