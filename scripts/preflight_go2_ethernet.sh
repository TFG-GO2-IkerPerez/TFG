#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# shellcheck disable=SC1091
source "$repo_root/scripts/lib/bootstrap_common.sh"
prepare_log_dir "$repo_root/var/go2_ethernet_logs"

interface=""
auto_interface="false"
host_cidr="${TFG_GO2_HOST_CIDR:-192.168.123.51/24}"
declare -a robot_ips=()
domain_id="${ROS_DOMAIN_ID:-0}"
discovery_timeout="${TFG_GO2_DISCOVERY_TIMEOUT:-12}"
open_ufw="false"
robot_network=""

usage() {
  cat <<EOF
Uso:
  ./scripts/preflight_go2_ethernet.sh --interface IFACE [opciones]
  ./scripts/preflight_go2_ethernet.sh --auto [opciones]

Opciones:
  --interface IFACE          Interfaz Ethernet conectada al Go2, por ejemplo enp3s0.
  --auto                    Intenta elegir una interfaz Ethernet activa.
  --host-cidr CIDR          IP temporal del PC en esa NIC. Default: $host_cidr
  --no-host-cidr            No configura IP temporal en la NIC.
  --robot-ip IP             IP conocida del Go2 para ping/ARP. Repetible.
  --domain ID               ROS_DOMAIN_ID. Default: $domain_id
  --timeout SEGUNDOS        Timeout de descubrimiento ROS2. Default: $discovery_timeout
  --open-ufw                Abre reglas UDP multicast en UFW para esa interfaz.

Notas:
  - No persiste cambios de IP. --host-cidr usa ip addr add temporal.
  - No arranca control del robot; solo prepara DDS y comprueba descubrimiento.
EOF
}

if [[ -n "${TFG_GO2_ROBOT_IPS:-}" ]]; then
  # shellcheck disable=SC2206
  robot_ips=($TFG_GO2_ROBOT_IPS)
elif [[ -n "${TFG_GO2_ROBOT_IP:-}" ]]; then
  robot_ips=("$TFG_GO2_ROBOT_IP")
else
  robot_ips=("192.168.123.18" "192.168.123.161")
fi

if [[ -n "${TFG_GO2_ROBOT_NETWORK:-}" ]]; then
  robot_network="$TFG_GO2_ROBOT_NETWORK"
elif [[ -n "$host_cidr" ]]; then
  robot_network="$(python3 - <<PY
import ipaddress
print(ipaddress.ip_interface("$host_cidr").network)
PY
)"
fi

while [[ $# -gt 0 ]]; do
  case "$1" in
    --interface)
      [[ $# -ge 2 ]] || { echo "Falta valor para --interface" >&2; exit 1; }
      interface="$2"
      shift 2
      ;;
    --auto)
      auto_interface="true"
      shift
      ;;
    --host-cidr)
      [[ $# -ge 2 ]] || { echo "Falta valor para --host-cidr" >&2; exit 1; }
      host_cidr="$2"
      shift 2
      ;;
    --no-host-cidr)
      host_cidr=""
      shift
      ;;
    --robot-ip)
      [[ $# -ge 2 ]] || { echo "Falta valor para --robot-ip" >&2; exit 1; }
      if (( ${#robot_ips[@]} == 2 )) && [[ "${robot_ips[0]}" == "192.168.123.18" && "${robot_ips[1]}" == "192.168.123.161" ]]; then
        robot_ips=()
      fi
      robot_ips+=("$2")
      shift 2
      ;;
    --domain)
      [[ $# -ge 2 ]] || { echo "Falta valor para --domain" >&2; exit 1; }
      domain_id="$2"
      shift 2
      ;;
    --timeout)
      [[ $# -ge 2 ]] || { echo "Falta valor para --timeout" >&2; exit 1; }
      discovery_timeout="$2"
      shift 2
      ;;
    --open-ufw)
      open_ufw="true"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Argumento no reconocido: $1" >&2
      usage >&2
      exit 1
      ;;
  esac
done

pick_ethernet_interface() {
  local candidate
  for candidate in /sys/class/net/en* /sys/class/net/eth*; do
    [[ -e "$candidate" ]] || continue
    local name
    name="$(basename "$candidate")"
    [[ "$name" == "lo" ]] && continue
    if [[ -f "$candidate/carrier" ]] && [[ "$(cat "$candidate/carrier" 2>/dev/null || echo 0)" == "1" ]]; then
      printf '%s\n' "$name"
      return 0
    fi
  done
  for candidate in /sys/class/net/en* /sys/class/net/eth*; do
    [[ -e "$candidate" ]] || continue
    basename "$candidate"
    return 0
  done
  return 1
}

phase "Preflight Go2 por Ethernet"

if [[ "$auto_interface" == "true" && -z "$interface" ]]; then
  if interface="$(pick_ethernet_interface)"; then
    pass "Interfaz Ethernet elegida: $interface"
  else
    fail "No se encontro interfaz Ethernet. Conecta cable o usa --interface IFACE."
    write_summary_files "$repo_root/var/host_audit/latest" "go2_ethernet_summary"
    exit 1
  fi
fi

if [[ -z "$interface" ]]; then
  echo "Debes indicar --interface IFACE o --auto." >&2
  usage >&2
  exit 1
fi

if ! ip link show "$interface" >/dev/null 2>&1; then
  fail "La interfaz no existe: $interface"
  ip -brief link >&2 || true
  write_summary_files "$repo_root/var/host_audit/latest" "go2_ethernet_summary"
  exit 1
fi

pass "Interfaz objetivo: $interface"
ip -brief addr show "$interface" || true

phase "Activando interfaz"
run_root ip link set "$interface" up
carrier_file="/sys/class/net/$interface/carrier"
if [[ -f "$carrier_file" && "$(cat "$carrier_file" 2>/dev/null || echo 0)" == "1" ]]; then
  pass "$interface tiene enlace fisico activo."
else
  warn "$interface no muestra carrier activo. Revisa cable, robot encendido o puerto Ethernet."
fi

if [[ -n "$host_cidr" ]]; then
  phase "Configurando IP temporal del PC"
  if ip -brief addr show "$interface" | grep -Fq "$host_cidr"; then
    pass "$host_cidr ya esta en $interface."
  else
    run_root ip addr add "$host_cidr" dev "$interface"
    pending "IP temporal anadida: $host_cidr en $interface. Se pierde al reiniciar o desconectar."
  fi
fi

if [[ "$open_ufw" == "true" ]] && command -v ufw >/dev/null 2>&1; then
  phase "Abriendo multicast en UFW para $interface"
  run_root ufw allow in on "$interface" proto udp to 224.0.0.0/4 || true
  run_root ufw allow out on "$interface" proto udp to 224.0.0.0/4 || true
  if [[ -n "$robot_network" ]]; then
    run_root ufw allow in on "$interface" from "$robot_network" || true
    run_root ufw allow out on "$interface" to "$robot_network" || true
    pass "Reglas UFW abiertas para la red del robot: $robot_network"
  else
    warn "No se pudo deducir la red del robot para abrir UFW unicast."
  fi
  run_root ufw reload || true
  pass "Reglas UFW solicitadas aplicadas o ya existentes."
fi

run_step "configure_ros_lab_network_go2" "$repo_root/scripts/configure_ros_lab_network.sh" --interface "$interface" --domain "$domain_id"

# shellcheck disable=SC1091
source "$repo_root/scripts/source_unitree_go2_env.sh"

if [[ -n "${TFG_UNITREE_ROS2_SETUP_LOADED:-}" ]]; then
  pass "Workspace Unitree ROS2 cargado: $TFG_UNITREE_ROS2_SETUP_LOADED"
else
  warn "Workspace Unitree ROS2 no cargado. Ejecuta bootstrap_deps.sh y compila .deps/unitree/unitree_ros2/cyclonedds_ws si necesitas tipos Go2."
fi

run_step "doctor_ros_lab_network" "$repo_root/scripts/doctor_ros_lab_network.sh"

if (( ${#robot_ips[@]} > 0 )); then
  phase "Ping/ARP robot"
  for robot_ip in "${robot_ips[@]}"; do
    if ping -c 2 -W 2 "$robot_ip"; then
      pass "Robot responde por ping: $robot_ip"
    else
      warn "No hay ping a $robot_ip. Puede estar apagado, en otra IP, bloqueando ICMP o sin ruta."
    fi
    ip neigh show dev "$interface" | grep -F "$robot_ip" || true
  done
fi

phase "Descubrimiento ROS2/DDS"
topics_log="$BOOTSTRAP_LOG_DIR/ros2_topic_list.log"
nodes_log="$BOOTSTRAP_LOG_DIR/ros2_node_list.log"

run_ros2_probe() {
  local log_file="$1"
  shift
  timeout -s INT -k 2 "$discovery_timeout" "$@" >"$log_file" 2>&1
}

set +e
run_ros2_probe "$topics_log" ros2 topic list
topics_rc=$?
run_ros2_probe "$nodes_log" ros2 node list
nodes_rc=$?
set -e

printf 'Topics log: %s\n' "$topics_log"
printf 'Nodes log:  %s\n' "$nodes_log"

if [[ "$topics_rc" -eq 0 && -s "$topics_log" ]]; then
  pass "ros2 topic list devolvio topicos."
  sed -n '1,40p' "$topics_log"
else
  warn "No se vieron topicos ROS2 durante ${discovery_timeout}s. Revisa interfaz, ROS_DOMAIN_ID, cable, firewall y estado del Go2."
  sed -n '1,40p' "$topics_log" || true
fi

if [[ "$nodes_rc" -eq 0 && -s "$nodes_log" ]]; then
  pass "ros2 node list devolvio nodos."
  sed -n '1,40p' "$nodes_log"
else
  warn "No se vieron nodos ROS2 durante ${discovery_timeout}s."
  sed -n '1,40p' "$nodes_log" || true
fi

phase "Resumen Go2 Ethernet"
cat <<EOF
Interfaz:         $interface
Host CIDR:        ${host_cidr:-no configurado por script}
Robot IPs:        ${robot_ips[*]:-no indicadas}
ROS_DOMAIN_ID:    $ROS_DOMAIN_ID
RMW:              $RMW_IMPLEMENTATION
CYCLONEDDS_URI:   ${CYCLONEDDS_URI:-}
ROS_LOCALHOST_ONLY:${ROS_LOCALHOST_ONLY:-<unset>}
Logs:             $BOOTSTRAP_LOG_DIR
EOF

write_summary_files "$repo_root/var/host_audit/latest" "go2_ethernet_summary"
bootstrap_exit_code
exit $?
