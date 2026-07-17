#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
python_bin="${PYTHON:-${repo_root}/.venv/bin/python}"

if [[ ! -x "${python_bin}" ]]; then
  printf 'ERROR: repository virtualenv not found: %s\n' "${python_bin}" >&2
  exit 2
fi
if [[ ! -x "${repo_root}/.venv-semantic-train/bin/python" ]]; then
  printf 'ERROR: run scripts/prepare_semantic_training_env.sh first.\n' >&2
  exit 2
fi

cd "${repo_root}"
exec "${python_bin}" tools/run_semantic_training_campaign.py "$@"
