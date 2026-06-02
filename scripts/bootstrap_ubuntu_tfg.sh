#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
venv_path="$repo_root/.venv"
python_bin="$venv_path/bin/python"
export PIP_PROGRESS_BAR=off

# shellcheck disable=SC1091
source "$repo_root/scripts/lib/bootstrap_common.sh"

prepare_log_dir "$repo_root/var/bootstrap_logs"

if [[ ! -d "$repo_root/.git" ]]; then
  echo "No se ha encontrado .git en $repo_root. Clona primero el repositorio y vuelve a ejecutar este script." >&2
  exit 1
fi

phase "Actualizando metadatos Git del repositorio"
git -C "$repo_root" fetch --all --prune || warn "No se pudo actualizar el metadata Git en este momento."

if [[ ! -x "$python_bin" ]]; then
  phase "Creando entorno virtual Python"
  rm -rf "$venv_path"
  python3 -m venv "$venv_path"
fi

phase "Instalando dependencias Python y hooks"
"$python_bin" -m pip install -q --upgrade pip
"$python_bin" -m pip install -q -r "$repo_root/requirements-dev.txt" pre-commit
(cd "$repo_root" && "$python_bin" -m pre_commit install --hook-type pre-commit --hook-type pre-push)

export TFG_REPO_ROOT="$repo_root"

run_inline_step "gh_auth" ensure_gh_auth
run_inline_step "ghcr_login" ghcr_login_with_gh

if ! docker_cli_available; then
  fail "Docker CLI no esta disponible; no se puede continuar con builds ni stacks locales."
  write_summary_files "$repo_root/var/host_audit/latest" "bootstrap_ubuntu_tfg_summary"
  bootstrap_exit_code
  exit $?
fi

if ! docker_ready_for_current_user; then
  if docker_ready_via_root; then
    warn "Docker requiere una sesion nueva para el usuario actual. Se omiten build y validacion mock en esta pasada."
    write_summary_files "$repo_root/var/host_audit/latest" "bootstrap_ubuntu_tfg_summary"
    bootstrap_exit_code
    exit $?
  fi

  fail "Docker no responde para este host; no se puede continuar con builds ni stacks locales."
  write_summary_files "$repo_root/var/host_audit/latest" "bootstrap_ubuntu_tfg_summary"
  bootstrap_exit_code
  exit $?
fi

run_step "build_docker_stack" bash "$repo_root/scripts/build_docker_stack.sh"
trap 'bash "$repo_root/scripts/down_tfg_stack.sh" >/dev/null 2>&1 || true' EXIT
run_step "run_mock_stack" bash "$repo_root/scripts/run_mock_stack.sh"
run_step "validate_mock_campaigns" bash "$repo_root/scripts/validate_mock_campaigns.sh"

phase "Bootstrap TFG completado"
printf 'Siguientes pasos recomendados:\n'
printf '  1. ./scripts/doctor_bootstrap_ready.sh\n'
printf '  2. ./scripts/doctor_bootstrap_ready.sh --with-mock\n'
printf '  3. ./scripts/validate_ghcr_release.sh\n'

write_summary_files "$repo_root/var/host_audit/latest" "bootstrap_ubuntu_tfg_summary"
bootstrap_exit_code
exit $?
