#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
python_bin="${TFG_PYTHON:-$repo_root/.venv/bin/python}"

if [[ ! -x "$python_bin" ]]; then
  if command -v python3 >/dev/null 2>&1; then
    python_bin="$(command -v python3)"
  else
    echo "[ERROR] No se encontro Python. Define TFG_PYTHON o crea .venv." >&2
    exit 2
  fi
fi

# Este wrapper solo delega al capturador subscribe-only. No publica topics ROS,
# no descarga modelos y no activa ningun runtime de movimiento.
exec "$python_bin" "$repo_root/tools/capture_yolo26_lab_dataset.py" "$@"
