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

phase "Instalando herramientas de robotica de fase 2"
apt_root update
apt_root install -y \
  ros-humble-navigation2 \
  ros-humble-nav2-bringup \
  ros-humble-slam-toolbox \
  ros-humble-aruco-ros \
  ros-humble-aruco-opencv \
  ros-humble-xacro \
  ros-humble-vision-opencv \
  ros-humble-image-tools \
  ros-humble-usb-cam \
  ros-humble-gazebo-ros-pkgs \
  ros-humble-gazebo-plugins \
  ros-humble-turtlebot3 \
  ros-humble-turtlebot3-msgs \
  ros-humble-turtlebot3-bringup \
  ros-humble-turtlebot3-gazebo \
  ros-humble-turtlebot3-simulations \
  ros-humble-rqt \
  ros-humble-rqt-common-plugins \
  ros-humble-rqt-image-view \
  ros-humble-rqt-tf-tree \
  ros-humble-plotjuggler-ros \
  ros-humble-tf2-tools \
  gazebo \
  v4l-utils

moveit_installed="false"
if apt-cache show ros-humble-moveit >/dev/null 2>&1; then
  phase "Instalando MoveIt para Humble"
  apt_root install -y \
    ros-humble-moveit \
    ros-humble-moveit-setup-assistant \
    ros-humble-moveit-resources-panda-description \
    ros-humble-moveit-resources-panda-moveit-config \
    ros-humble-moveit-visual-tools
  moveit_installed="true"
elif apt-cache show ros-humble-moveit2 >/dev/null 2>&1; then
  phase "Instalando MoveIt2 para Humble"
  apt_root install -y ros-humble-moveit2
  moveit_installed="true"
fi

# shellcheck disable=SC1091
source "$repo_root/scripts/source_ros_env.sh"

phase "Fase 2 completada"
cat <<EOF
Herramientas instaladas:
- nav2
- slam-toolbox
- aruco_ros
- usb_cam + image_tools
- rqt + rqt_common_plugins + plotjuggler
- rqt_image_view + v4l-utils para camaras USB
- xacro
- vision-opencv
- gazebo classic + gazebo_ros
- turtlebot3 + turtlebot3_gazebo
- MoveIt instalado: ${moveit_installed}

Notas:
- Esta fase no forma parte del cold-start v2.
- ArUco se apoya en OpenCV/vision-opencv y en codigo del proyecto.
- Valida despues con:
  - ./scripts/doctor_ubuntu_robotics_tools.sh
  - ./scripts/smoke_ubuntu_gui_local.sh --timeout 8
  - ./scripts/smoke_nav2_sim.sh
  - docs/usuario/14_Nav2_y_simulacion_local.md
EOF
