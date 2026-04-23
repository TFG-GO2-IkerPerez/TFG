#!/usr/bin/env bash
set -euo pipefail

if [[ "$(uname -s)" != "Linux" ]]; then
  echo "Este script solo soporta Linux." >&2
  exit 1
fi

if grep -qiE "(microsoft|wsl)" /proc/version 2>/dev/null; then
  echo "Este script es para Ubuntu nativo. En WSL usa ./scripts/bootstrap_wsl_ros_gui.sh." >&2
  exit 1
fi

if [[ -f /etc/os-release ]]; then
  # shellcheck disable=SC1091
  . /etc/os-release
else
  echo "No existe /etc/os-release." >&2
  exit 1
fi

if [[ "${ID:-}" != "ubuntu" || "${VERSION_ID:-}" != "22.04" ]]; then
  echo "Este script exige Ubuntu 22.04 nativo. Detectado: ${PRETTY_NAME:-desconocido}." >&2
  exit 1
fi

if [[ "$(id -u)" -eq 0 ]]; then
  SUDO=""
else
  SUDO="sudo"
fi

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

phase() {
  printf '\n[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"
}

run_root() {
  if [[ -z "$SUDO" ]]; then
    "$@"
  elif [[ -n "${TFG_SUDO_PASSWORD:-}" ]]; then
    printf '%s\n' "$TFG_SUDO_PASSWORD" | sudo -S -p "" -v
    sudo -n "$@"
  else
    "$SUDO" "$@"
  fi
}

apt_root() {
  run_root apt-get -o Dpkg::Progress-Fancy=1 -o APT::Color=1 "$@"
}

phase "Instalando utilidades graficas base para Ubuntu nativo"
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

phase "Instalando ROS Humble desktop y herramientas graficas"
apt_root update
apt_root install -y \
  ros-humble-desktop \
  ros-humble-rosbag2 \
  ros-humble-rviz2 \
  ros-humble-rqt \
  ros-humble-rqt-common-plugins \
  ros-humble-demo-nodes-cpp \
  ros-humble-demo-nodes-py \
  ros-humble-rmw-cyclonedds-cpp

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

if ! grep -Fq "source /opt/ros/humble/setup.bash" "$target_bashrc"; then
  printf '\nsource /opt/ros/humble/setup.bash\n' >>"$target_bashrc"
fi

mkdir -p "$repo_root/var/rosbags"

# shellcheck disable=SC1091
source "$repo_root/scripts/source_ros_env.sh"

phase "Validando comandos ROS graficos"
if ! command -v ros2 >/dev/null 2>&1; then
  echo "ros2 no esta disponible tras cargar source_ros_env.sh." >&2
  exit 1
fi
if ! command -v rviz2 >/dev/null 2>&1; then
  echo "rviz2 no esta disponible tras cargar source_ros_env.sh." >&2
  exit 1
fi
if ! ros2 bag --help >/dev/null 2>&1; then
  echo "ros2 bag no esta disponible tras cargar source_ros_env.sh." >&2
  exit 1
fi
if ! command -v gz >/dev/null 2>&1 && ! command -v gazebo >/dev/null 2>&1; then
  echo "Ni gz ni gazebo estan disponibles tras la instalacion." >&2
  exit 1
fi

phase "Bootstrap ROS grafico nativo completado"
cat <<EOF
Bootstrap ROS grafico para Ubuntu nativo completado.

Resumen:
- Ubuntu: ${PRETTY_NAME:-desconocido}
- ROS: humble
- Gazebo instalado: ${gazebo_installed}
- Directorio rosbag2: ${repo_root}/var/rosbags

Siguientes pasos:
1. Abre una nueva shell Ubuntu.
2. Ejecuta ./scripts/doctor_ros_graphics.sh
3. Ejecuta ./scripts/rosbag_record.sh --label demo /chatter
4. Ejecuta glxinfo -B
5. Ejecuta rviz2
6. Si Gazebo esta instalado, ejecuta gz sim o gazebo
EOF
