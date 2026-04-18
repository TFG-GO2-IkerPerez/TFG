#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
venv_path="$repo_root/.venv"
python_bin="$venv_path/bin/python"

if [[ ! -x "$python_bin" ]]; then
  rm -rf "$venv_path"
  python3 -m venv --upgrade-deps "$venv_path"
fi

"$python_bin" -m pip install --upgrade pip
"$python_bin" -m pip install -r "$repo_root/requirements-dev.txt" pre-commit
"$python_bin" -m pre_commit install --hook-type pre-commit --hook-type pre-push

export TFG_REPO_ROOT="$repo_root"
bash "$repo_root/scripts/build_docker_stack.sh"

echo "Entorno host listo en $venv_path"
echo "Hooks instalados: pre-commit y pre-push"
echo "Imagenes Docker locales listas"
echo "Siguiente paso: ./scripts/run_mock_stack.sh"
