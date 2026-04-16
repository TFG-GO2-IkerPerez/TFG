#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
log_dir="$repo_root/var/bootstrap_logs"
mkdir -p "$log_dir"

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

phase() {
  printf '\n[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"
}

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
    phase "sudo ya esta validado"
    return 0
  fi

  if [[ -n "${TFG_SUDO_PASSWORD:-}" ]]; then
    phase "Validando sudo con credencial no interactiva"
    printf '%s\n' "$TFG_SUDO_PASSWORD" | sudo -S -v
  else
    phase "Validando sudo"
    sudo -v
  fi
}

run_step() {
  local name="$1"
  shift
  local safe_name
  safe_name="$(printf '%s' "$name" | tr '[:space:]/:' '___')"
  local attempt
  local max_attempts=2
  for attempt in $(seq 1 "$max_attempts"); do
    local log_file="$log_dir/${safe_name}.attempt${attempt}.log"
    local start_ts
    start_ts="$(date +%s)"
    phase "INICIO: $name (intento ${attempt}/${max_attempts})"
    printf 'Log: %s\n' "$log_file"
    if "$@" 2>&1 | tee "$log_file"; then
      local end_ts
      end_ts="$(date +%s)"
      phase "FIN: $name ($(("$end_ts" - "$start_ts"))s)"
      return 0
    fi
    local end_ts
    end_ts="$(date +%s)"
    if [[ "$attempt" -lt "$max_attempts" ]]; then
      phase "REINTENTO: $name fallo tras $(("$end_ts" - "$start_ts"))s"
      sleep 3
    else
      phase "ERROR: $name fallo tras $(("$end_ts" - "$start_ts"))s"
      return 1
    fi
  done
}

ensure_gh_auth() {
  if gh auth status >/dev/null 2>&1; then
    phase "GitHub CLI ya autenticado"
    return 0
  fi

  local token="${GH_TOKEN:-${GITHUB_TOKEN:-}}"
  if [[ -z "$token" ]]; then
    echo "Falta autenticacion de GitHub CLI. Exporta GH_TOKEN o GITHUB_TOKEN y relanza el script." >&2
    return 1
  fi

  phase "Autenticando GitHub CLI con token"
  printf '%s' "$token" | gh auth login --with-token
}

ensure_ghcr_login() {
  if ! gh auth status >/dev/null 2>&1; then
    echo "gh no esta autenticado; no se puede iniciar sesion en GHCR." >&2
    return 1
  fi

  phase "Autenticando GHCR con el usuario activo de GitHub"
  gh auth token | docker login ghcr.io -u "$(gh api user --jq .login)" --password-stdin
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
  echo "No se ha encontrado ningun setup.bash de ROS en /opt/ros." >&2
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
run_step "gh_auth" ensure_gh_auth
run_step "ghcr_login" ensure_ghcr_login
run_step "bootstrap_ubuntu_tfg" bash "$repo_root/scripts/bootstrap_ubuntu_tfg.sh"

source_ros_log="$log_dir/source_ros_env.attempt1.log"
phase "INICIO: source_ros_env (intento 1/1)"
printf 'Log: %s\n' "$source_ros_log"
source_ros_env >"$source_ros_log" 2>&1
cat "$source_ros_log"
phase "FIN: source_ros_env (0s)"

run_step "doctor_ubuntu_host" bash "$repo_root/scripts/doctor_ubuntu_host.sh"
run_step "doctor_wsl_graphics" bash "$repo_root/scripts/doctor_wsl_graphics.sh"
run_step "doctor_ros_graphics" bash "$repo_root/scripts/doctor_ros_graphics.sh"
run_step "collect_ubuntu_audit_bundle" bash "$repo_root/scripts/collect_ubuntu_audit_bundle.sh"

phase "Comprobando comandos graficos"
command -v rviz2
if command -v gz >/dev/null 2>&1; then
  command -v gz
fi
if command -v gazebo >/dev/null 2>&1; then
  command -v gazebo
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
- ./scripts/validate_mock_campaigns.sh
- ./scripts/collect_ubuntu_audit_bundle.sh
EOF
