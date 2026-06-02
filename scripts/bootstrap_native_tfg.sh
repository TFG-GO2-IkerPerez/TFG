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
  echo "Este bootstrap unificado exige Ubuntu 22.04 nativo. Detectado: ${PRETTY_NAME:-desconocido}." >&2
  exit 1
fi

if grep -qiE "(microsoft|wsl)" /proc/version 2>/dev/null; then
  echo "Este script es para Ubuntu nativo. En WSL usa ./scripts/bootstrap_wsl_tfg.sh." >&2
  exit 1
fi

# shellcheck disable=SC1091
source "$repo_root/scripts/lib/bootstrap_common.sh"
prepare_log_dir "$log_dir"

prime_sudo() {
  if sudo -n true >/dev/null 2>&1; then
    pass "sudo ya esta validado."
    return 0
  fi

  phase "Validando sudo"
  if [[ -n "${TFG_SUDO_PASSWORD:-}" ]]; then
    printf '%s\n' "$TFG_SUDO_PASSWORD" | sudo -S -p "" -v
  else
    sudo -v
  fi
}

source_ros_env() {
  if [[ ! -f "$repo_root/scripts/source_ros_env.sh" ]]; then
    fail "No existe $repo_root/scripts/source_ros_env.sh."
    return 1
  fi
  phase "Cargando entorno ROS desde scripts/source_ros_env.sh"
  # shellcheck disable=SC1090
  source "$repo_root/scripts/source_ros_env.sh"
  if ! command -v ros2 >/dev/null 2>&1; then
    fail "ros2 no esta disponible tras source_ros_env.sh."
    return 1
  fi
}

phase "Bootstrap Ubuntu nativo TFG unificado"
printf 'Repo: %s\n' "$repo_root"
printf 'Ubuntu: %s\n' "${PRETTY_NAME:-desconocido}"

prime_sudo
( while true; do sudo -n true; sleep 50; done ) 2>/dev/null &
KEEP_SUDO_PID=$!
trap 'kill "$KEEP_SUDO_PID" >/dev/null 2>&1 || true' EXIT

run_step "check_ubuntu_prereqs" bash "$repo_root/scripts/check_ubuntu_prereqs.sh"
run_step "bootstrap_ubuntu_host" bash "$repo_root/scripts/bootstrap_ubuntu_host.sh"
run_step "bootstrap_ubuntu_ros_gui" bash "$repo_root/scripts/bootstrap_ubuntu_ros_gui.sh"
run_inline_step "gh_auth" ensure_gh_auth
run_inline_step "ghcr_login" ghcr_login_with_gh
run_step "bootstrap_ubuntu_tfg" bash "$repo_root/scripts/bootstrap_ubuntu_tfg.sh"
run_inline_step "source_ros_env" source_ros_env
run_step "doctor_ubuntu_host" bash "$repo_root/scripts/doctor_ubuntu_host.sh"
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

phase "Bootstrap Ubuntu nativo completado"
cat <<EOF
Listo para trabajar en Ubuntu nativo.

Siguientes comandos utiles:
- source ~/.bashrc
- bash ./scripts/update_host_repos.sh
- source ./scripts/source_ros_env.sh
- rviz2
- gz sim
- ./scripts/rosbag_record.sh --label demo /chatter
- cd $repo_root
- ./scripts/doctor_bootstrap_ready.sh
- ./scripts/doctor_bootstrap_ready.sh --with-mock
- ./scripts/run_hw_stack.sh
- ./scripts/run_hw_release.sh
EOF

write_summary_files "$repo_root/var/host_audit/latest" "bootstrap_native_tfg_summary"
bootstrap_exit_code
exit $?
