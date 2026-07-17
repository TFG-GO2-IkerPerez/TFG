#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV_DIR="${TFG_SEMANTIC_TRAIN_VENV:-${REPO_ROOT}/.venv-semantic-train}"
PYTHON_BIN="${VENV_DIR}/bin/python"

cd "${REPO_ROOT}"
if [[ ! -x "${PYTHON_BIN}" ]]; then
  python3 -m venv "${VENV_DIR}"
fi

"${PYTHON_BIN}" -m pip install --upgrade pip wheel setuptools
"${PYTHON_BIN}" -m pip install -r requirements-semantic-train.txt
mkdir -p "${REPO_ROOT}/var/semantic"
"${PYTHON_BIN}" -m pip freeze > "${REPO_ROOT}/var/semantic/semantic-train-lock.txt"
printf 'Semantic training environment ready: %s\n' "${VENV_DIR}"
