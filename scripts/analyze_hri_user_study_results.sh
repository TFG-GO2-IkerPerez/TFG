#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
results="${1:-$repo_root/var/hri_user_study/latest/results.json}"
output_dir="${2:-$repo_root/var/hri_user_study/analysis_latest}"

python_bin="${PYTHON:-$repo_root/.venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then
  python_bin="python3"
fi

if [[ ! -f "$results" ]]; then
  echo "[FAIL] No existe results JSON: $results" >&2
  echo "Uso: ./scripts/analyze_hri_user_study_results.sh <results.json> [output_dir]" >&2
  exit 1
fi

"$python_bin" "$repo_root/tools/analyze_hri_user_study.py" \
  --results "$results" \
  --protocol "$repo_root/config/hri/non_expert_user_study_protocol.json" \
  --output-dir "$output_dir"

printf '[PASS] Analisis estudio HRI: %s\n' "$output_dir"
