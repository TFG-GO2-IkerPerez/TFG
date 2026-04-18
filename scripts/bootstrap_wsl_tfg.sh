#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
log_dir="$repo_root/var/bootstrap_logs"

if [[ ! -f /etc/os-release ]]; then
  echo "No existe /etc/os-release." >&2
  exit 1
fi

# shellcheck disable=SC1091
. /etc/os-release

if [[ "${ID:-}" != "ubuntu" || "${VERSION_ID:-}" != "22.04" ]]; then
  echo "Este bootstrap unificado exige Ubuntu 22.04 en WSL. Detectado: ${PRETTY_NAME:-desconocido}." >&2
  exit 1
fi

if ! grep -qiE "(microsoft|wsl)" /proc/version 2>/dev/null; then
  echo "Este script es solo para WSL2." >&2
  exit 1
fi

# shellcheck disable=SC1091
source "$repo_root/scripts/lib/bootstrap_common.sh"
prepare_log_dir "$log_dir"

source_graphics_env() {
  local graphics_env="${HOME}/.config/tfg/wsl.graphics.env"
  if [[ -f "$graphics_env" ]]; then
    phase "Cargando configuracion grafica desde $graphics_env"
    set -a
    # shellcheck disable=SC1090
    source "$graphics_env"
    set +a
  fi
}

prime_sudo() {
  if sudo -n true >/dev/null 2>&1; then
    pass "sudo ya esta validado."
    return 0
  fi

  phase "Validando sudo"
  sudo -v
}

source_ros_env() {
  local ros_setup
  for ros_setup in /opt/ros/humble/setup.bash /opt/ros/jazzy/setup.bash; do
    if [[ -f "$ros_setup" ]]; then
      phase "Cargando entorno ROS desde $ros_setup"
      set +u
      # shellcheck disable=SC1090
      source "$ros_setup"
      set -u
      return 0
    fi
  done
  fail "No se ha encontrado ningun setup.bash de ROS en /opt/ros."
  return 1
}

phase "Bootstrap WSL TFG unificado"
printf 'Repo: %s\n' "$repo_root"
printf 'Ubuntu: %s\n' "${PRETTY_NAME:-desconocido}"
printf 'WSL distro: %s\n' "${WSL_DISTRO_NAME:-desconocido}"

prime_sudo
( while true; do sudo -n true; sleep 50; done ) 2>/dev/null &
KEEP_SUDO_PID=$!
trap 'kill "$KEEP_SUDO_PID" >/dev/null 2>&1 || true' EXIT

run_step "bootstrap_ubuntu_host" bash "$repo_root/scripts/bootstrap_ubuntu_host.sh"
run_step "bootstrap_wsl_ros_gui" bash "$repo_root/scripts/bootstrap_wsl_ros_gui.sh"
source_graphics_env
run_inline_step "gh_auth" ensure_gh_auth
run_inline_step "ghcr_login" ghcr_login_with_gh
run_step "bootstrap_ubuntu_tfg" bash "$repo_root/scripts/bootstrap_ubuntu_tfg.sh"
run_inline_step "source_ros_env" source_ros_env
run_step "doctor_ubuntu_host" bash "$repo_root/scripts/doctor_ubuntu_host.sh"
run_step "doctor_wsl_graphics" bash "$repo_root/scripts/doctor_wsl_graphics.sh"
run_step "doctor_ros_graphics" bash "$repo_root/scripts/doctor_ros_graphics.sh"
run_step "collect_ubuntu_audit_bundle" bash "$repo_root/scripts/collect_ubuntu_audit_bundle.sh"

phase "Comprobando comandos graficos"
if command -v rviz2 >/dev/null 2>&1; then
  pass "rviz2 disponible."
else
  warn "rviz2 no esta en PATH."
fi
if command -v gz >/dev/null 2>&1; then
  pass "gz disponible."
fi
if command -v gazebo >/dev/null 2>&1; then
  pass "gazebo disponible."
fi
if [[ -n "${MESA_D3D12_DEFAULT_ADAPTER_NAME:-}" ]]; then
  printf 'Adaptador grafico preferido: %s\n' "$MESA_D3D12_DEFAULT_ADAPTER_NAME"
fi

phase "Bootstrap WSL TFG completado"
cat <<EOF
Listo para trabajar.

Siguientes comandos utiles:
- source ~/.bashrc
- rviz2
- gz sim
- cd $repo_root
- ./scripts/doctor_bootstrap_ready.sh
- ./scripts/doctor_bootstrap_ready.sh --with-mock
EOF

write_summary_files "$repo_root/var/host_audit/latest" "bootstrap_wsl_tfg_summary"
bootstrap_exit_code
exit $?
