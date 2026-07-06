#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

python_bin="${PYTHON:-python3}"
if [[ -x "$repo_root/.venv/bin/python" && -z "${PYTHON:-}" ]]; then
  python_bin="$repo_root/.venv/bin/python"
fi

exec "$python_bin" "$repo_root/tools/benchmark_semantic_interpreters.py" "$@"
