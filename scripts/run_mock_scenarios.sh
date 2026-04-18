#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
python_bin="$repo_root/.venv/bin/python"
runner_script="$repo_root/tools/run_mock_scenarios.py"
base_url="${1:-http://127.0.0.1:8000}"
campaign="${2:-baseline_contract}"

if [[ -x "$python_bin" ]]; then
  "$python_bin" "$runner_script" --base-url "$base_url" --campaign "$campaign"
else
  python3 "$runner_script" --base-url "$base_url" --campaign "$campaign"
fi
