#!/usr/bin/env bash
set -euo pipefail

if [[ "$(id -u)" -ne 0 ]]; then
  echo "Este script debe ejecutarse como root dentro de WSL." >&2
  exit 1
fi

export DEBIAN_FRONTEND=noninteractive

apt-get update
apt-get install -y \
  locales \
  software-properties-common \
  curl \
  wget \
  git \
  rsync \
  build-essential \
  cmake \
  openssl \
  jq \
  net-tools \
  mesa-utils \
  python3-pip \
  python3-colcon-common-extensions \
  python3.12-venv \
  python3-dev \
  python3-pydantic \
  ca-certificates \
  gnupg \
  lsb-release

locale-gen en_US en_US.UTF-8
update-locale LC_ALL=en_US.UTF-8 LANG=en_US.UTF-8

add-apt-repository -y universe
apt-get install -y curl

ros_apt_source_version="$(
  curl -s https://api.github.com/repos/ros-infrastructure/ros-apt-source/releases/latest \
    | python3 -c 'import json,sys; print(json.load(sys.stdin)["tag_name"])'
)"

ubuntu_codename="$(
  . /etc/os-release
  printf '%s\n' "${UBUNTU_CODENAME:-${VERSION_CODENAME}}"
)"

curl -L \
  -o /tmp/ros2-apt-source.deb \
  "https://github.com/ros-infrastructure/ros-apt-source/releases/download/${ros_apt_source_version}/ros2-apt-source_${ros_apt_source_version}.${ubuntu_codename}_all.deb"

dpkg -i /tmp/ros2-apt-source.deb
apt-get update
apt-get install -y \
  ros-dev-tools \
  ros-jazzy-desktop \
  ros-jazzy-rosbag2 \
  ros-jazzy-rmw-cyclonedds-cpp \
  ros-jazzy-rmw-fastrtps-cpp \
  ros-jazzy-rmw-fastrtps-dynamic-cpp \
  ros-jazzy-demo-nodes-cpp \
  ros-jazzy-demo-nodes-py \
  ros-jazzy-rviz2 \
  ros-jazzy-rqt \
  ros-jazzy-rqt-common-plugins \
  x11-apps \
  gnome-text-editor

target_user="${WSL_TARGET_USER:-}"
if [[ -z "$target_user" ]] && getent passwd tfg >/dev/null 2>&1; then
  target_user="tfg"
fi
if [[ -z "$target_user" ]]; then
  target_user="$(awk -F: '$3 >= 1000 && $1 != "nobody" { print $1; exit }' /etc/passwd)"
fi

if [[ -z "$target_user" ]]; then
  echo "No se ha podido detectar el usuario objetivo de WSL." >&2
  exit 1
fi

user_home="$(getent passwd "$target_user" | cut -d: -f6)"
user_bashrc="${user_home}/.bashrc"

if ! grep -Fq "source /opt/ros/jazzy/setup.bash" "$user_bashrc"; then
  printf '\nsource /opt/ros/jazzy/setup.bash\n' >> "$user_bashrc"
fi

echo "ROS 2 Jazzy instalado en WSL."
echo "Abre una nueva shell Ubuntu o ejecuta: source /opt/ros/jazzy/setup.bash"
echo "Usuario objetivo configurado: $target_user"
