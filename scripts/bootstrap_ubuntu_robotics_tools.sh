#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

if [[ ! -f /etc/os-release ]]; then
  echo "No existe /etc/os-release." >&2
  exit 1
fi

# shellcheck disable=SC1091
. /etc/os-release

if [[ "${ID:-}" != "ubuntu" || "${VERSION_ID:-}" != "22.04" ]]; then
  echo "Este script exige Ubuntu 22.04 nativo. Detectado: ${PRETTY_NAME:-desconocido}." >&2
  exit 1
fi

if grep -qiE "(microsoft|wsl)" /proc/version 2>/dev/null; then
  echo "Este script es para Ubuntu nativo. En WSL esta fase no es oficial." >&2
  exit 1
fi

if [[ "$(id -u)" -eq 0 ]]; then
  SUDO=""
else
  SUDO="sudo"
fi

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

phase "Instalando herramientas de robotica de fase 2"
apt_root update
apt_root install -y \
  ros-humble-navigation2 \
  ros-humble-nav2-bringup \
  ros-humble-slam-toolbox \
  ros-humble-xacro \
  ros-humble-vision-opencv

moveit_installed="false"
if apt-cache show ros-humble-moveit >/dev/null 2>&1; then
  phase "Instalando MoveIt para Humble"
  apt_root install -y ros-humble-moveit
  moveit_installed="true"
elif apt-cache show ros-humble-moveit2 >/dev/null 2>&1; then
  phase "Instalando MoveIt2 para Humble"
  apt_root install -y ros-humble-moveit2
  moveit_installed="true"
fi

phase "Fase 2 completada"
cat <<EOF
Herramientas instaladas:
- nav2
- slam-toolbox
- xacro
- vision-opencv
- MoveIt instalado: ${moveit_installed}

Notas:
- Esta fase no forma parte del cold-start v2.
- ArUco se apoya en OpenCV/vision-opencv y en codigo del proyecto.
- Valida despues con doctor_bootstrap_ready.sh y con la guia publica de laboratorio.
EOF
