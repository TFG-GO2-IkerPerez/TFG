#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV_DIR="${TFG_SEMANTIC_TRAIN_VENV:-${REPO_ROOT}/.venv-semantic-train}"
PYTHON_BIN="${VENV_DIR}/bin/python"

if [[ ! -x "${PYTHON_BIN}" ]]; then
  printf 'ERROR: run scripts/prepare_semantic_training_env.sh first.\n' >&2
  exit 2
fi

cd "${REPO_ROOT}"
exec "${PYTHON_BIN}" tools/train_semantic_interpreter_lora.py "$@"
