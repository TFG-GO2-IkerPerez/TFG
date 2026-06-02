#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
python_bin="$repo_root/.venv/bin/python"
runner_script="$repo_root/tools/run_mock_scenarios.py"
base_url="http://127.0.0.1:8000"
campaign="baseline_contract"

if [[ $# -gt 0 && "$1" != --* ]]; then
  base_url="${1:-$base_url}"
  campaign="${2:-$campaign}"
else
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --base-url)
        base_url="${2:?Falta URL}"
        shift 2
        ;;
      --campaign)
        campaign="${2:?Falta campania}"
        shift 2
        ;;
      *)
        echo "Argumento no reconocido: $1" >&2
        exit 2
        ;;
    esac
  done
fi

if [[ -x "$python_bin" ]]; then
  "$python_bin" "$runner_script" --base-url "$base_url" --campaign "$campaign"
else
  python3 "$runner_script" --base-url "$base_url" --campaign "$campaign"
fi
