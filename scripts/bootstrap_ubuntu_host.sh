#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck disable=SC1091
source "$repo_root/scripts/lib/bootstrap_common.sh"

if [[ "$(uname -s)" != "Linux" ]]; then
  echo "Este script solo soporta Linux." >&2
  exit 1
fi

if [[ -f /etc/os-release ]]; then
  # shellcheck disable=SC1091
  . /etc/os-release
else
  echo "No existe /etc/os-release." >&2
  exit 1
fi

if [[ "${ID:-}" != "ubuntu" ]]; then
  echo "Se esperaba Ubuntu y se detecto ${PRETTY_NAME:-desconocido}." >&2
  exit 1
fi

case "${VERSION_ID:-}" in
  "22.04"|"24.04")
    ;;
  *)
    echo "Solo se soporta Ubuntu 22.04 o 24.04. Se detecto ${PRETTY_NAME:-desconocido}." >&2
    exit 1
    ;;
esac

is_wsl="false"
if grep -qiE "(microsoft|wsl)" /proc/version 2>/dev/null; then
  is_wsl="true"
fi

target_user="${SUDO_USER:-${USER:-$(id -un)}}"
target_home="$(getent passwd "$target_user" | cut -d: -f6)"

probe_url() {
  local url="$1"
  local label="$2"
  if curl -fsSI --connect-timeout 8 "$url" >/dev/null 2>&1; then
    pass "$label accesible."
  else
    warn "$label no responde en este momento."
  fi
}

phase "Deteccion del entorno"
if [[ "$is_wsl" == "true" ]]; then
  printf 'Entorno detectado: Ubuntu sobre WSL2.\n'
else
  printf 'Entorno detectado: Ubuntu host nativo.\n'
fi
printf 'Perfil de compatibilidad: %s\n' "${PRETTY_NAME:-desconocido}"
printf 'Usuario objetivo: %s\n' "$target_user"

if [[ "${VERSION_ID:-}" == "24.04" && "$is_wsl" != "true" ]]; then
  warn "Ubuntu 24.04 host nativo no es el host homologado principal del proyecto."
fi

phase "Comprobaciones previas"
if [[ "$(dpkg --print-architecture)" == "amd64" ]]; then
  pass "Arquitectura amd64 detectada."
else
  warn "La arquitectura $(dpkg --print-architecture) no es la ruta principal validada."
fi

available_kb="$(df -Pk "$HOME" | awk 'NR==2 {print $4}')"
available_gb=$((available_kb / 1024 / 1024))
printf 'Espacio libre en %s: %s GB\n' "$HOME" "$available_gb"
if (( available_gb < 40 )); then
  warn "Espacio libre bajo para Docker, ROS y builds."
else
  pass "Espacio libre suficiente para el bootstrap."
fi

probe_url "https://github.com" "GitHub"
probe_url "https://download.docker.com/linux/ubuntu" "Repositorio Docker"
probe_url "https://cli.github.com/packages" "Repositorio GitHub CLI"

phase "Preparando dependencias base del host Ubuntu ${VERSION_ID:-desconocido}"
apt_root update
apt_root install -y ca-certificates curl git gnupg jq lsb-release python3 python3-pip python3-venv

if [[ "$is_wsl" == "true" ]]; then
  phase "Instalando utilidades graficas base para WSLg"
  apt_root install -y mesa-utils x11-apps
fi

if [[ "$is_wsl" != "true" ]]; then
  phase "Configurando repositorio oficial de Docker Engine"
  run_root install -m 0755 -d /etc/apt/keyrings
  run_root curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  run_root chmod a+r /etc/apt/keyrings/docker.asc
  printf 'deb [arch=%s signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu %s stable\n' \
    "$(dpkg --print-architecture)" \
    "${UBUNTU_CODENAME:-$VERSION_CODENAME}" | \
    run_root tee /etc/apt/sources.list.d/docker.list >/dev/null
fi

phase "Configurando repositorio oficial de GitHub CLI"
run_root install -d -m 0755 /etc/apt/keyrings
run_root curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg -o /etc/apt/keyrings/githubcli-archive-keyring.gpg
run_root chmod go+r /etc/apt/keyrings/githubcli-archive-keyring.gpg
printf 'deb [arch=%s signed-by=/etc/apt/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main\n' \
  "$(dpkg --print-architecture)" | \
  run_root tee /etc/apt/sources.list.d/github-cli.list >/dev/null

phase "Actualizando indices APT del host"
apt_root update

phase "Instalando GitHub CLI"
apt_root install -y gh

if [[ "$is_wsl" == "true" ]]; then
  printf 'Entorno WSL detectado. Se reutilizara Docker Desktop como backend.\n'
else
  phase "Instalando Docker Engine y plugins"
  apt_root install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
fi

if [[ "$is_wsl" != "true" ]] && getent group docker >/dev/null 2>&1; then
  if id -nG "$target_user" | tr ' ' '\n' | grep -qx docker; then
    pass "El usuario $target_user ya pertenece al grupo docker."
  else
    run_root usermod -aG docker "$target_user"
    warn "Se ha anadido $target_user al grupo docker. Una sesion nueva heredara el acceso al socket."
  fi
fi

phase "Verificaciones finales del host"
printf 'git: %s\n' "$(git --version)"
printf 'python: %s\n' "$(python3 --version)"
printf 'gh: %s\n' "$(gh --version | head -n 1)"

if docker_cli_available; then
  if docker_ready_for_current_user; then
    pass "Docker accesible en la sesion actual."
    printf 'docker: %s\n' "$(docker version --format '{{.Server.Version}}' 2>/dev/null || docker version | head -n 1)"
    printf 'compose: %s\n' "$(docker compose version)"
  elif docker_ready_via_root; then
    warn "Docker instalado y daemon activo, pero la sesion actual aun no puede usar el socket sin sudo."
    printf 'docker(root): %s\n' "$(run_root docker version --format '{{.Server.Version}}' 2>/dev/null || true)"
    printf 'compose(root): %s\n' "$(run_root docker compose version 2>/dev/null || true)"
  else
    fail "Docker CLI existe pero el daemon no responde todavia."
  fi
elif [[ "$is_wsl" == "true" ]]; then
  fail "Docker CLI no esta visible dentro de WSL. Activa la integracion WSL de Docker Desktop."
else
  fail "Docker CLI no esta disponible tras la instalacion."
fi

if [[ "$is_wsl" != "true" ]]; then
  if run_root systemctl is-active docker >/dev/null 2>&1; then
    pass "Servicio docker activo."
  else
    fail "El servicio docker no esta activo."
  fi
fi

if [[ -n "$target_home" && -d "$target_home" ]]; then
  printf 'HOME objetivo: %s\n' "$target_home"
fi

summary_dir="$repo_root/var/host_audit/latest"
write_summary_files "$summary_dir" "bootstrap_ubuntu_host_summary"
printf 'Resumen: %s WARN, %s FAIL\n' "$BOOTSTRAP_WARN_COUNT" "$BOOTSTRAP_FAIL_COUNT"

if [[ "$is_wsl" == "true" ]]; then
  printf 'Siguiente paso recomendado: ./scripts/bootstrap_wsl_ros_gui.sh\n'
else
  printf 'Siguiente paso recomendado: ./scripts/bootstrap_ubuntu_tfg.sh\n'
fi

bootstrap_exit_code
exit $?
