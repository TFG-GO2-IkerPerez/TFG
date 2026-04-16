#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
venv_path="$repo_root/.venv"
python_bin="$venv_path/bin/python"
export PIP_PROGRESS_BAR=on

phase() {
  printf '\n[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"
}

if [[ ! -d "$repo_root/.git" ]]; then
  echo "No se ha encontrado .git en $repo_root. Clona primero el repositorio y vuelve a ejecutar este script." >&2
  exit 1
fi

phase "Actualizando metadatos Git del repositorio"
git -C "$repo_root" fetch --all --prune || true

if [[ ! -x "$python_bin" ]]; then
  phase "Creando entorno virtual Python"
  rm -rf "$venv_path"
  python3 -m venv "$venv_path"
fi

phase "Instalando dependencias Python y hooks"
"$python_bin" -m pip install --upgrade pip
"$python_bin" -m pip install -r "$repo_root/requirements-dev.txt" pre-commit
"$python_bin" -m pre_commit install --hook-type pre-commit --hook-type pre-push

export TFG_REPO_ROOT="$repo_root"

if gh auth status >/dev/null 2>&1; then
  gh_user="$(gh api user --jq .login)"
  gh auth token | docker login ghcr.io -u "$gh_user" --password-stdin
else
  echo "gh auth status no esta autenticado. Ejecuta 'gh auth login' y despues repite el login de GHCR." >&2
fi

phase "Construyendo imagenes locales"
"$repo_root/scripts/build_docker_stack.sh"
trap '"$repo_root/scripts/down_tfg_stack.sh" >/dev/null 2>&1 || true' EXIT
phase "Levantando stack mock local"
"$repo_root/scripts/run_mock_stack.sh"
phase "Ejecutando campañas mock de validacion"
"$repo_root/scripts/validate_mock_campaigns.sh"

phase "Bootstrap TFG completado"
echo "Bootstrap TFG completado. Siguientes pasos recomendados:"
echo "  1. ./scripts/doctor_ubuntu_host.sh"
echo "  2. ./scripts/collect_ubuntu_audit_bundle.sh"
echo "  3. ./scripts/validate_ghcr_release.sh"
