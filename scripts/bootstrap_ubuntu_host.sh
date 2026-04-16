#!/usr/bin/env bash
set -euo pipefail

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

if [[ "$(id -u)" -eq 0 ]]; then
  SUDO=""
else
  SUDO="sudo"
fi
TARGET_USER="${SUDO_USER:-${USER:-$(id -un)}}"

phase() {
  printf '\n[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"
}

run_root() {
  if [[ -n "$SUDO" ]]; then
    "$SUDO" "$@"
  else
    "$@"
  fi
}

apt_root() {
  run_root apt-get -o Dpkg::Progress-Fancy=1 -o APT::Color=1 "$@"
}

if [[ "$is_wsl" == "true" ]]; then
  echo "Entorno detectado: Ubuntu sobre WSL2."
else
  echo "Entorno detectado: Ubuntu host nativo."
fi

if [[ "${VERSION_ID:-}" == "22.04" ]]; then
  echo "Perfil de compatibilidad: Ubuntu 22.04. Recomendado para maxima paridad con Docker y ROS Humble."
else
  echo "Perfil de compatibilidad: Ubuntu 24.04. Valido para WSL2 y herramientas graficas; ROS nativo ira por Jazzy."
fi

if [[ "${VERSION_ID:-}" == "24.04" && "$is_wsl" != "true" ]]; then
  echo "Ubuntu 24.04 esta soportado para WSL2. Para host nativo homologado del proyecto se sigue prefiriendo Ubuntu 22.04." >&2
fi

phase "Preparando dependencias base del host Ubuntu ${VERSION_ID:-desconocido}"
apt_root update
apt_root install -y ca-certificates curl git gnupg jq lsb-release python3 python3-pip python3-venv

if [[ "$is_wsl" == "true" ]]; then
  phase "Instalando utilidades graficas base para WSLg"
  apt_root install -y mesa-utils x11-apps
fi

docker_available="false"
if command -v docker >/dev/null 2>&1 || [[ -x /mnt/wsl/docker-desktop/cli-tools/usr/bin/docker ]]; then
  docker_available="true"
fi

if [[ "$is_wsl" != "true" ]]; then
  phase "Configurando repositorio oficial de Docker Engine"
  run_root install -m 0755 -d /etc/apt/keyrings
  run_root curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  run_root chmod a+r /etc/apt/keyrings/docker.asc
  echo \
    "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu \
    ${UBUNTU_CODENAME:-$VERSION_CODENAME} stable" | \
    run_root tee /etc/apt/sources.list.d/docker.list >/dev/null
fi

phase "Configurando repositorio oficial de GitHub CLI"
run_root mkdir -p -m 755 /etc/apt/keyrings
run_root bash -lc 'curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg | dd of=/etc/apt/keyrings/githubcli-archive-keyring.gpg'
run_root chmod go+r /etc/apt/keyrings/githubcli-archive-keyring.gpg
echo \
  "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" | \
  run_root tee /etc/apt/sources.list.d/github-cli.list >/dev/null

if [[ "$is_wsl" == "true" ]]; then
  echo "Entorno WSL detectado. Se reutilizara Docker Desktop como backend y se omitira Docker Engine local."
else
  echo "Instalando Docker Engine, Compose plugin y GitHub CLI..."
fi
phase "Actualizando indices APT del host"
apt_root update
phase "Instalando GitHub CLI"
apt_root install -y gh

if [[ "$is_wsl" != "true" ]]; then
  phase "Instalando Docker Engine y plugins"
  apt_root install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
fi

if [[ "$is_wsl" != "true" ]] && getent group docker >/dev/null 2>&1; then
  if id -nG "$TARGET_USER" | tr ' ' '\n' | grep -qx docker; then
    echo "El usuario $TARGET_USER ya pertenece al grupo docker."
  else
    run_root usermod -aG docker "$TARGET_USER"
    echo "Se ha anadido $TARGET_USER al grupo docker. Cierra sesion y vuelve a entrar para aplicar el cambio."
  fi
fi

phase "Verificaciones finales del host"
git --version
python3 --version
gh --version

if command -v docker >/dev/null 2>&1; then
  docker version
  docker compose version
elif [[ "$is_wsl" == "true" ]]; then
  echo "Docker CLI no esta visible dentro de WSL. Activa la integracion WSL de Docker Desktop para Ubuntu-22.04 y repite este script." >&2
  exit 1
fi

if [[ "$is_wsl" == "true" ]]; then
  echo "WSL detectado. Siguiente paso recomendado para ROS visual: ./scripts/bootstrap_wsl_ros_gui.sh"
else
  echo "Host Ubuntu listo. Siguiente paso: ./scripts/bootstrap_ubuntu_tfg.sh"
fi
