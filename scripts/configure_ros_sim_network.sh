#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# shellcheck disable=SC1091
source "$repo_root/scripts/lib/bootstrap_common.sh"

interface=""
check_only_requested="false"
apply_firewall="false"
confirm_firewall="false"

usage() {
  cat <<'EOF'
Uso:
  ./scripts/configure_ros_sim_network.sh [--auto|--interface IFACE] [opciones]

Permite descubrimiento CycloneDDS multicast en la interfaz activa usada por
Gazebo/RViz/smokes. Por defecto solo inspecciona UFW y no cambia reglas.

Opciones:
  --auto                Elige la interfaz de la ruta por defecto (opcion por defecto).
  --interface IFACE     Fuerza una interfaz, por ejemplo wlp3s0.
  --check-only          Informa sin cambiar UFW (alias compatible del modo por defecto).
  --apply-firewall      Solicita aplicar las reglas UFW tras confirmacion explicita.
  --confirm-firewall    Confirma una aplicacion no interactiva; exige --apply-firewall.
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
      check_only_requested="true"
      shift
      ;;
    --apply-firewall)
      apply_firewall="true"
      shift
      ;;
    --confirm-firewall)
      confirm_firewall="true"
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

if [[ "$check_only_requested" == "true" && "$apply_firewall" == "true" ]]; then
  fail "--check-only y --apply-firewall son modos incompatibles."
  exit 2
fi
if [[ "$confirm_firewall" == "true" && "$apply_firewall" != "true" ]]; then
  fail "--confirm-firewall exige --apply-firewall."
  exit 2
fi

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
  if [[ "$apply_firewall" == "true" ]]; then
    fail "UFW no esta instalado; no se pueden aplicar las reglas solicitadas."
    exit 1
  fi
  pass "UFW no instalado; no hay reglas UFW que configurar."
  exit 0
fi

read_ufw_status() {
  if [[ "$(id -u)" -eq 0 ]]; then
    ufw status 2>/dev/null
  elif command -v sudo >/dev/null 2>&1 && sudo -n true >/dev/null 2>&1; then
    sudo -n ufw status 2>/dev/null
  else
    return 1
  fi
}

if [[ "$apply_firewall" != "true" ]]; then
  printf 'Modo UFW: comprobacion read-only (sin cambios).\n'
  if rules="$(read_ufw_status)"; then
    if grep -Fq "224.0.0.0/4/udp on $interface" <<<"$rules"; then
      pass "UFW permite multicast DDS entrante en $interface."
    else
      warn "Falta regla multicast DDS entrante en $interface. Para aplicarla usa --apply-firewall y confirma la operacion."
    fi
  else
    pending "No hay acceso read-only no interactivo a UFW; no se ha modificado nada."
  fi
  exit 0
fi

if [[ "$confirm_firewall" != "true" ]]; then
  if ! bootstrap_is_tty; then
    fail "La aplicacion UFW no interactiva exige --apply-firewall --confirm-firewall."
    exit 1
  fi

  expected_confirmation="APLICAR UFW EN $interface"
  printf 'Se modificara UFW para permitir multicast DDS en %s.\n' "$interface" >&2
  printf 'Escribe exactamente "%s" para continuar: ' "$expected_confirmation" >&2
  IFS= read -r confirmation
  if [[ "$confirmation" != "$expected_confirmation" ]]; then
    fail "Confirmacion UFW rechazada; no se ha modificado ninguna regla."
    exit 1
  fi
fi

printf 'Modo UFW: aplicacion explicitamente confirmada.\n'
run_root ufw allow in on "$interface" proto udp to 224.0.0.0/4
run_root ufw allow out on "$interface" proto udp to 224.0.0.0/4
run_root ufw reload
pass "UFW permite descubrimiento multicast CycloneDDS en $interface."
