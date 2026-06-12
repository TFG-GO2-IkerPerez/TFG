#!/usr/bin/env bash
# Instala las herramientas de observabilidad/evidencia aceptadas en la
# auditoria 2026-06-12: Foxglove Bridge, storage MCAP para rosbag2 y
# PlotJuggler. Solo paquetes apt oficiales de ROS Humble.
#
# Uso (Ubuntu nativo):
#   TFG_SUDO_PASSWORD='<password sudo>' ./scripts/bootstrap_observability_tools.sh
set -euo pipefail

PACKAGES=(
  ros-humble-foxglove-bridge
  ros-humble-rosbag2-storage-mcap
  ros-humble-plotjuggler-ros
)

run_sudo() {
  if [[ -n "${TFG_SUDO_PASSWORD:-}" ]]; then
    echo "$TFG_SUDO_PASSWORD" | sudo -S "$@"
  else
    sudo "$@"
  fi
}

echo "[TFG] Instalando: ${PACKAGES[*]}"
run_sudo apt-get update -qq
run_sudo apt-get install -y "${PACKAGES[@]}"

echo "[TFG] Verificacion:"
for pkg in "${PACKAGES[@]}"; do
  if dpkg -s "$pkg" >/dev/null 2>&1; then
    echo "[PASS] $pkg instalado"
  else
    echo "[FAIL] $pkg NO instalado" >&2
    exit 1
  fi
done
echo "[PASS] Observabilidad lista. Lanza el bridge con ./scripts/run_foxglove_bridge.sh"
