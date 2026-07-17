#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
python_bin="${TFG_PYTHON:-$repo_root/.venv/bin/python}"

if [[ ! -x "$python_bin" ]]; then
  python_bin="$(command -v python3)"
fi

# Importa solo decisiones humanas ya revisadas y archivos locales. No abre una
# interfaz, no genera etiquetas, no carga modelos y no accede a red o ROS.
exec "$python_bin" "$repo_root/tools/import_yolo26_reviewed_annotations.py" "$@"
