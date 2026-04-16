#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

if [[ "$(uname -s)" != "Linux" ]]; then
  echo "Este script solo soporta Linux dentro de WSL." >&2
  exit 1
fi

if ! grep -qiE "(microsoft|wsl)" /proc/version 2>/dev/null; then
  echo "No se ha detectado WSL2. Usa este script solo dentro de Ubuntu sobre WSL." >&2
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
  "22.04")
    ros_distro="humble"
    ;;
  "24.04")
    ros_distro="jazzy"
    ;;
  *)
    echo "Solo se soporta Ubuntu 22.04 o 24.04 dentro de WSL." >&2
    exit 1
    ;;
esac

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

echo "Preparando WSL2 para ROS visual."
echo "Ubuntu detectado: ${PRETTY_NAME:-desconocido}"
echo "ROS nativo seleccionado: ${ros_distro}"

phase "Instalando utilidades base para WSLg y ROS"
apt_root update
apt_root install -y \
  curl \
  ca-certificates \
  gnupg \
  lsb-release \
  mesa-utils \
  x11-apps \
  dbus-x11 \
  python3-venv

phase "Configurando keyring APT de ROS 2"
run_root mkdir -p /etc/apt/keyrings

if [[ ! -f /etc/apt/keyrings/ros-archive-keyring.gpg ]]; then
  curl -fsSL https://raw.githubusercontent.com/ros/rosdistro/master/ros.key | \
    run_root gpg --dearmor -o /etc/apt/keyrings/ros-archive-keyring.gpg
fi

ubuntu_codename="${UBUNTU_CODENAME:-${VERSION_CODENAME:-}}"
echo \
  "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/ros-archive-keyring.gpg] http://packages.ros.org/ros2/ubuntu ${ubuntu_codename} main" | \
  run_root tee /etc/apt/sources.list.d/ros2.list >/dev/null

phase "Instalando ROS ${ros_distro} desktop y herramientas graficas"
apt_root update
apt_root install -y \
  "ros-${ros_distro}-desktop" \
  "ros-${ros_distro}-rviz2" \
  "ros-${ros_distro}-rqt" \
  "ros-${ros_distro}-rqt-common-plugins" \
  "ros-${ros_distro}-demo-nodes-cpp" \
  "ros-${ros_distro}-demo-nodes-py" \
  "ros-${ros_distro}-rmw-cyclonedds-cpp"

gazebo_installed="false"
if apt-cache show gz-harmonic >/dev/null 2>&1; then
  phase "Instalando Gazebo Harmonic"
  apt_root install -y gz-harmonic
  gazebo_installed="true"
elif apt-cache show gazebo >/dev/null 2>&1; then
  phase "Instalando Gazebo clasico"
  apt_root install -y gazebo
  gazebo_installed="true"
fi

target_user="${SUDO_USER:-${USER:-$(id -un)}}"
target_home="$(getent passwd "$target_user" | cut -d: -f6)"
target_bashrc="${target_home}/.bashrc"

if ! grep -Fq "source /opt/ros/${ros_distro}/setup.bash" "$target_bashrc"; then
  printf '\nsource /opt/ros/%s/setup.bash\n' "$ros_distro" >>"$target_bashrc"
fi

phase "Configurando adaptador grafico preferido para WSLg"
bash "$repo_root/scripts/configure_wsl_graphics_adapter.sh"

phase "Bootstrap ROS visual completado"
cat <<EOF
Bootstrap ROS visual para WSL completado.

Resumen:
- Ubuntu: ${PRETTY_NAME:-desconocido}
- ROS: ${ros_distro}
- Gazebo instalado: ${gazebo_installed}

Siguientes pasos:
1. Abre una nueva shell Ubuntu.
2. Ejecuta ./scripts/doctor_wsl_graphics.sh
3. Ejecuta glxinfo -B
4. Ejecuta rviz2
5. Si Gazebo esta instalado, ejecuta gz sim o gazebo
EOF
