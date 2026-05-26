#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# shellcheck disable=SC1091
source "$repo_root/scripts/lib/bootstrap_common.sh"

interface=""
check_only="false"

usage() {
  cat <<'EOF'
Uso:
  ./scripts/configure_ros_sim_network.sh [--auto|--interface IFACE] [--check-only]

Permite descubrimiento CycloneDDS multicast en la interfaz activa usada por
Gazebo/RViz/smokes. La simulacion se aisla por ROS_DOMAIN_ID, no bloqueando DDS.

Opciones:
  --auto              Elige la interfaz de la ruta por defecto (opcion por defecto).
  --interface IFACE   Fuerza una interfaz, por ejemplo wlp3s0.
  --check-only        Informa sin cambiar UFW.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --auto)
      interface=""
      shift
      ;;
    --interface)
      interface="${2:?Falta interfaz para --interface}"
      shift 2
      ;;
    --check-only)
      check_only="true"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Argumento no reconocido: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

if [[ -z "$interface" ]]; then
  interface="$(ip route show default 2>/dev/null | awk '{print $5; exit}')"
fi
if [[ -z "$interface" || ! -d "/sys/class/net/$interface" ]]; then
  fail "No se pudo resolver una interfaz activa para simulacion DDS."
  exit 1
fi

phase "Red CycloneDDS para simulacion visual"
printf 'Interfaz activa: %s\n' "$interface"
printf 'Dominio recomendado de simulacion: %s\n' "${TFG_SIM_ROS_DOMAIN_ID:-42}"

if ! command -v ufw >/dev/null 2>&1; then
  pass "UFW no instalado; no hay reglas UFW que configurar."
  exit 0
fi

if [[ "$check_only" == "true" ]]; then
  if sudo -n true >/dev/null 2>&1; then
    rules="$(sudo -n ufw status 2>/dev/null || true)"
    if grep -Fq "224.0.0.0/4/udp on $interface" <<<"$rules"; then
      pass "UFW permite multicast DDS entrante en $interface."
    else
      warn "Falta regla multicast DDS entrante en $interface. Ejecuta este script sin --check-only."
    fi
  else
    pending "No hay sudo no interactivo; no se inspeccionan reglas UFW en modo check-only."
  fi
  exit 0
fi

run_root ufw allow in on "$interface" proto udp to 224.0.0.0/4
run_root ufw allow out on "$interface" proto udp to 224.0.0.0/4
run_root ufw reload
pass "UFW permite descubrimiento multicast CycloneDDS en $interface."
