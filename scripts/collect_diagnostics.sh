#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
python_bin="$repo_root/.venv/bin/python"
script_path="$repo_root/tools/collect_diagnostics.py"
base_url="${1:-http://127.0.0.1:8000}"

if [[ -x "$python_bin" ]]; then
  "$python_bin" "$script_path" --profile generic --base-url "$base_url"
else
  python3 "$script_path" --profile generic --base-url "$base_url"
fi
