#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# shellcheck disable=SC1091
source "$repo_root/scripts/lib/bootstrap_common.sh"

interface=""
auto_interface="false"
host_cidr="${TFG_GO2_HOST_CIDR:-192.168.123.51/24}"
declare -a robot_ips=()
domain_id="${ROS_DOMAIN_ID:-0}"
discovery_timeout="${TFG_GO2_DISCOVERY_TIMEOUT:-12}"
configure_network="false"
open_ufw="false"
manifest_path=""
restore_path=""
robot_network=""
manifest_id=""
interface_was_up="false"
interface_brought_up="false"
host_cidr_added="false"
restored="false"
declare -a ufw_rules_added=()

usage() {
  cat <<EOF
Uso:
  ./scripts/preflight_go2_ethernet.sh --interface IFACE [opciones]
  ./scripts/preflight_go2_ethernet.sh --auto [opciones]
  ./scripts/preflight_go2_ethernet.sh --restore MANIFEST

Por defecto es una auditoria: no cambia NIC, IP, UFW ni configuracion DDS.

Opciones:
  --interface IFACE          Interfaz Ethernet conectada al Go2, por ejemplo enp3s0.
  --auto                     Intenta elegir una interfaz Ethernet activa.
  --host-cidr CIDR           IP del PC que se comprueba o, con --configure, se anade.
  --no-host-cidr             No comprueba ni anade IP temporal en la NIC.
  --robot-ip IP              IP conocida del Go2 para ping/ARP. Repetible.
  --domain ID                ROS_DOMAIN_ID (0..232). Default: $domain_id
  --timeout SEGUNDOS         Timeout de descubrimiento ROS2. Default: $discovery_timeout
  --configure                Autoriza subir la NIC y anadir solo el CIDR ausente.
  --open-ufw                 Con --configure, anade reglas UFW etiquetadas y reversibles.
  --manifest PATH            Destino del manifiesto atomico de cambios propios.
  --restore MANIFEST         Revierte de forma idempotente los cambios de ese manifiesto.

Notas:
  - --configure crea un manifiesto antes de modificar la NIC. Conserva su ruta
    y ejecuta --restore MANIFEST al terminar la sesion de laboratorio.
  - Este script no persiste CycloneDDS ni ROS_DOMAIN_ID en ~/.config; exporta
    el dominio validado solo para sus probes y los procesos que lance.
  - No arranca control ni publica comandos para el robot.
EOF
}

validate_domain_id() {
  local value="$1"
  if [[ ! "$value" =~ ^[0-9]{1,3}$ ]] || ((10#$value > 232)); then
    echo "ROS_DOMAIN_ID debe ser un entero entre 0 y 232: $value" >&2
    return 1
  fi
}

validate_host_cidr() {
  local value="$1"
  python3 - "$value" <<'PY'
import ipaddress
import sys

try:
    interface = ipaddress.ip_interface(sys.argv[1])
except ValueError:
    raise SystemExit(1)
if interface.version != 4:
    raise SystemExit(1)
PY
}

network_from_cidr() {
  local value="$1"
  python3 - "$value" <<'PY'
import ipaddress
import sys

print(ipaddress.ip_interface(sys.argv[1]).network)
PY
}

validate_robot_network() {
  local value="$1"
  python3 - "$value" <<'PY'
import ipaddress
import sys

try:
    network = ipaddress.ip_network(sys.argv[1], strict=False)
except ValueError:
    raise SystemExit(1)
if network.version != 4:
    raise SystemExit(1)
PY
}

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

host_cidr_is_present() {
  ip -o -4 addr show dev "$interface" 2>/dev/null |
    awk '{print $4}' |
    grep -Fxq "$host_cidr"
}

write_manifest() {
  local target="$1"
  local directory temp
  directory="$(dirname "$target")"
  mkdir -p "$directory"
  temp="$(mktemp "$directory/.go2_ethernet_manifest.XXXXXX")"
  TFG_PREFLIGHT_MANIFEST_ID="$manifest_id" \
    TFG_PREFLIGHT_INTERFACE="$interface" \
    TFG_PREFLIGHT_HOST_CIDR="$host_cidr" \
    TFG_PREFLIGHT_ROBOT_NETWORK="$robot_network" \
    TFG_PREFLIGHT_INTERFACE_WAS_UP="$interface_was_up" \
    TFG_PREFLIGHT_INTERFACE_BROUGHT_UP="$interface_brought_up" \
    TFG_PREFLIGHT_HOST_CIDR_ADDED="$host_cidr_added" \
    TFG_PREFLIGHT_UFW_RULES="$(IFS=$'\037'; printf '%s' "${ufw_rules_added[*]}")" \
    TFG_PREFLIGHT_RESTORED="$restored" \
    python3 - "$temp" <<'PY'
import json
import os
import sys
from datetime import datetime, timezone

def boolean(name: str) -> bool:
    return os.environ[name] == "true"

payload = {
    "schema": "tfg.go2-ethernet-preflight-changes.v1",
    "manifest_id": os.environ["TFG_PREFLIGHT_MANIFEST_ID"],
    "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    "interface": os.environ["TFG_PREFLIGHT_INTERFACE"],
    "host_cidr": os.environ["TFG_PREFLIGHT_HOST_CIDR"],
    "robot_network": os.environ["TFG_PREFLIGHT_ROBOT_NETWORK"],
    "interface_was_up": boolean("TFG_PREFLIGHT_INTERFACE_WAS_UP"),
    "changes": {
        "interface_brought_up": boolean("TFG_PREFLIGHT_INTERFACE_BROUGHT_UP"),
        "host_cidr_added": boolean("TFG_PREFLIGHT_HOST_CIDR_ADDED"),
        "ufw_rules_added": [
            item
            for item in os.environ["TFG_PREFLIGHT_UFW_RULES"].split("\x1f")
            if item
        ],
    },
    "restored": boolean("TFG_PREFLIGHT_RESTORED"),
}
with open(sys.argv[1], "w", encoding="utf-8") as handle:
    json.dump(payload, handle, indent=2, sort_keys=True)
    handle.write("\n")
PY
  chmod 600 "$temp"
  mv -f "$temp" "$target"
}

manifest_value_lines() {
  local path="$1"
  python3 - "$path" <<'PY'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as handle:
    payload = json.load(handle)
if payload.get("schema") != "tfg.go2-ethernet-preflight-changes.v1":
    raise SystemExit("manifest schema not supported")
interface = payload.get("interface")
host_cidr = payload.get("host_cidr")
robot_network = payload.get("robot_network")
manifest_id = payload.get("manifest_id")
changes = payload.get("changes")
if not all(isinstance(value, str) and value for value in (interface, manifest_id)):
    raise SystemExit("manifest identity is invalid")
if not isinstance(host_cidr, str):
    raise SystemExit("manifest host CIDR is invalid")
if not isinstance(robot_network, str):
    raise SystemExit("manifest robot network is invalid")
if not isinstance(changes, dict):
    raise SystemExit("manifest changes are invalid")
for key in ("interface_brought_up", "host_cidr_added"):
    if not isinstance(changes.get(key), bool):
        raise SystemExit("manifest changes are invalid")
rules = changes.get("ufw_rules_added", [])
allowed_rules = {"multicast-in", "multicast-out", "robot-in", "robot-out"}
if not isinstance(rules, list) or any(rule not in allowed_rules for rule in rules):
    raise SystemExit("manifest UFW rules are invalid")
print(f"interface\t{interface}")
print(f"host_cidr\t{host_cidr}")
print(f"robot_network\t{robot_network}")
print(f"manifest_id\t{manifest_id}")
print(f"interface_brought_up\t{str(changes['interface_brought_up']).lower()}")
print(f"host_cidr_added\t{str(changes['host_cidr_added']).lower()}")
print(f"restored\t{str(bool(payload.get('restored'))).lower()}")
for rule in rules:
    print(f"ufw_rule\t{rule}")
PY
}

mark_manifest_restored() {
  local path="$1"
  local directory temp
  directory="$(dirname "$path")"
  temp="$(mktemp "$directory/.go2_ethernet_manifest.XXXXXX")"
  python3 - "$path" "$temp" <<'PY'
import json
import sys
from datetime import datetime, timezone

with open(sys.argv[1], encoding="utf-8") as handle:
    payload = json.load(handle)
payload["restored"] = True
payload["restored_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
with open(sys.argv[2], "w", encoding="utf-8") as handle:
    json.dump(payload, handle, indent=2, sort_keys=True)
    handle.write("\n")
PY
  chmod 600 "$temp"
  mv -f "$temp" "$path"
}

ufw_rule_command() {
  local action="$1"
  local rule="$2"
  local rule_comment="tfg-go2-preflight-$manifest_id"
  local -a command=(ufw)
  case "$action" in
    allow)
      command+=(allow)
      ;;
    delete)
      command+=(--force delete allow)
      ;;
    *)
      return 2
      ;;
  esac
  case "$rule" in
    multicast-in)
      run_root "${command[@]}" in on "$interface" proto udp to 224.0.0.0/4 comment "$rule_comment"
      ;;
    multicast-out)
      run_root "${command[@]}" out on "$interface" proto udp to 224.0.0.0/4 comment "$rule_comment"
      ;;
    robot-in)
      run_root "${command[@]}" in on "$interface" from "$robot_network" comment "$rule_comment"
      ;;
    robot-out)
      run_root "${command[@]}" out on "$interface" to "$robot_network" comment "$rule_comment"
      ;;
    *)
      return 2
      ;;
  esac
}

restore_manifest() {
  local path="$1"
  local key value restore_failed="false"
  local restore_interface="" restore_cidr="" restore_robot_network="" restore_manifest_id=""
  local restore_link="false" restore_cidr_added="false" restore_complete="false"
  local -a restore_ufw_rules=()

  [[ -f "$path" ]] || { echo "[FAIL] No existe el manifiesto: $path" >&2; return 1; }
  while IFS=$'\t' read -r key value; do
    case "$key" in
      interface) restore_interface="$value" ;;
      host_cidr) restore_cidr="$value" ;;
      robot_network) restore_robot_network="$value" ;;
      manifest_id) restore_manifest_id="$value" ;;
      interface_brought_up) restore_link="$value" ;;
      host_cidr_added) restore_cidr_added="$value" ;;
      restored) restore_complete="$value" ;;
      ufw_rule) restore_ufw_rules+=("$value") ;;
    esac
  done < <(manifest_value_lines "$path")

  if [[ "$restore_complete" == "true" ]]; then
    echo "[INFO] El manifiesto ya estaba restaurado: $path"
    return 0
  fi

  interface="$restore_interface"
  host_cidr="$restore_cidr"
  manifest_id="$restore_manifest_id"
  if [[ -n "$host_cidr" ]] && ! validate_host_cidr "$host_cidr"; then
    echo "[FAIL] El manifiesto contiene un CIDR no valido." >&2
    return 1
  fi
  if [[ "$restore_cidr_added" == "true" && -z "$host_cidr" ]]; then
    echo "[FAIL] El manifiesto marca una IP anadida sin CIDR asociado." >&2
    return 1
  fi
  robot_network="$restore_robot_network"
  if [[ -n "$robot_network" ]] && ! validate_robot_network "$robot_network"; then
    echo "[FAIL] El manifiesto contiene una red de robot no valida." >&2
    return 1
  fi

  phase "Restaurando cambios propios Go2 Ethernet"
  for rule in "${restore_ufw_rules[@]}"; do
    if ! ufw_rule_command delete "$rule"; then
      echo "[FAIL] No se pudo retirar la regla UFW propia: $rule" >&2
      restore_failed="true"
    fi
  done
  if (( ${#restore_ufw_rules[@]} > 0 )); then
    run_root ufw reload || restore_failed="true"
  fi
  if [[ "$restore_cidr_added" == "true" ]]; then
    if host_cidr_is_present; then
      if run_root ip addr del "$host_cidr" dev "$interface"; then
        echo "[PASS] IP temporal retirada: $host_cidr"
      else
        echo "[FAIL] No se pudo retirar la IP temporal: $host_cidr" >&2
        restore_failed="true"
      fi
    else
      echo "[INFO] La IP temporal ya no estaba presente: $host_cidr"
    fi
  fi
  if [[ "$restore_link" == "true" ]]; then
    if run_root ip link set "$interface" down; then
      echo "[PASS] Interfaz devuelta a estado administrativo down: $interface"
    else
      echo "[FAIL] No se pudo devolver la interfaz a down: $interface" >&2
      restore_failed="true"
    fi
  fi

  if [[ "$restore_failed" == "true" ]]; then
    echo "[FAIL] Restauracion incompleta; conserva el manifiesto y repite --restore." >&2
    return 1
  fi
  mark_manifest_restored "$path"
  echo "[PASS] Restauracion idempotente completada: $path"
}

if [[ -n "${TFG_GO2_ROBOT_IPS:-}" ]]; then
  # shellcheck disable=SC2206
  robot_ips=($TFG_GO2_ROBOT_IPS)
elif [[ -n "${TFG_GO2_ROBOT_IP:-}" ]]; then
  robot_ips=("$TFG_GO2_ROBOT_IP")
else
  robot_ips=("192.168.123.18" "192.168.123.161")
fi

while [[ $# -gt 0 ]]; do
  case "$1" in
    --interface)
      [[ $# -ge 2 ]] || { echo "Falta valor para --interface" >&2; exit 2; }
      interface="$2"
      shift 2
      ;;
    --auto)
      auto_interface="true"
      shift
      ;;
    --host-cidr)
      [[ $# -ge 2 ]] || { echo "Falta valor para --host-cidr" >&2; exit 2; }
      host_cidr="$2"
      shift 2
      ;;
    --no-host-cidr)
      host_cidr=""
      shift
      ;;
    --robot-ip)
      [[ $# -ge 2 ]] || { echo "Falta valor para --robot-ip" >&2; exit 2; }
      if (( ${#robot_ips[@]} == 2 )) && [[ "${robot_ips[0]}" == "192.168.123.18" && "${robot_ips[1]}" == "192.168.123.161" ]]; then
        robot_ips=()
      fi
      robot_ips+=("$2")
      shift 2
      ;;
    --domain)
      [[ $# -ge 2 ]] || { echo "Falta valor para --domain" >&2; exit 2; }
      domain_id="$2"
      shift 2
      ;;
    --timeout)
      [[ $# -ge 2 ]] || { echo "Falta valor para --timeout" >&2; exit 2; }
      discovery_timeout="$2"
      shift 2
      ;;
    --configure)
      configure_network="true"
      shift
      ;;
    --open-ufw)
      open_ufw="true"
      shift
      ;;
    --manifest)
      [[ $# -ge 2 ]] || { echo "Falta valor para --manifest" >&2; exit 2; }
      manifest_path="$2"
      shift 2
      ;;
    --restore)
      [[ $# -ge 2 ]] || { echo "Falta valor para --restore" >&2; exit 2; }
      restore_path="$2"
      shift 2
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

if [[ -n "$restore_path" ]]; then
  if [[ "$configure_network" == "true" || "$open_ufw" == "true" || -n "$interface" || "$auto_interface" == "true" || -n "$manifest_path" ]]; then
    echo "--restore no se combina con opciones de auditoria o configuracion." >&2
    exit 2
  fi
  restore_manifest "$restore_path"
  exit $?
fi

if ! validate_domain_id "$domain_id"; then
  exit 2
fi
domain_id="$((10#$domain_id))"
export ROS_DOMAIN_ID="$domain_id"

if [[ "$open_ufw" == "true" && "$configure_network" != "true" ]]; then
  echo "--open-ufw requiere --configure; la auditoria por defecto no modifica UFW." >&2
  exit 2
fi
if [[ -n "$host_cidr" ]] && ! validate_host_cidr "$host_cidr"; then
  echo "--host-cidr debe ser un CIDR IPv4 valido: $host_cidr" >&2
  exit 2
fi
if [[ -n "${TFG_GO2_ROBOT_NETWORK:-}" ]]; then
  robot_network="$TFG_GO2_ROBOT_NETWORK"
elif [[ -n "$host_cidr" ]]; then
  robot_network="$(network_from_cidr "$host_cidr")"
fi
if [[ -n "$robot_network" ]] && ! validate_robot_network "$robot_network"; then
  echo "La red del robot debe ser una red IPv4 valida: $robot_network" >&2
  exit 2
fi

if [[ "$auto_interface" == "true" && -z "$interface" ]]; then
  if interface="$(pick_ethernet_interface)"; then
    pass "Interfaz Ethernet elegida: $interface"
  else
    fail "No se encontro interfaz Ethernet. Conecta cable o usa --interface IFACE."
    exit 1
  fi
fi
if [[ -z "$interface" ]]; then
  echo "Debes indicar --interface IFACE o --auto." >&2
  usage >&2
  exit 2
fi
if ! ip link show "$interface" >/dev/null 2>&1; then
  fail "La interfaz no existe: $interface"
  ip -brief link >&2 || true
  exit 1
fi

prepare_log_dir "$repo_root/var/go2_ethernet_logs"
phase "Preflight Go2 por Ethernet"
pass "Interfaz objetivo: $interface"
ip -brief addr show "$interface" || true

link_flags="$(ip -o link show dev "$interface" 2>/dev/null | sed -n 's/^[^<]*<\([^>]*\)>.*/\1/p')"
if [[ ",$link_flags," == *,UP,* ]]; then
  interface_was_up="true"
fi

if [[ "$configure_network" == "true" ]]; then
  manifest_id="$(date -u +%Y%m%dT%H%M%SZ)-$$"
  manifest_path="${manifest_path:-$repo_root/var/go2_ethernet_logs/manifests/go2_ethernet_${manifest_id}.json}"
  write_manifest "$manifest_path"
  echo "[INFO] Manifiesto atomico de cambios propios: $manifest_path"

  if [[ "$interface_was_up" != "true" ]]; then
    if run_root ip link set "$interface" up; then
      interface_brought_up="true"
      write_manifest "$manifest_path"
      pass "Interfaz activada por esta sesion: $interface"
    else
      fail "No se pudo activar la interfaz: $interface"
    fi
  else
    pass "La interfaz ya estaba administrativamente activa."
  fi
else
  echo "[INFO] Auditoria read-only: no se cambia el estado de la NIC ni la IP."
fi

carrier_file="/sys/class/net/$interface/carrier"
if [[ -f "$carrier_file" && "$(cat "$carrier_file" 2>/dev/null || echo 0)" == "1" ]]; then
  pass "$interface tiene enlace fisico activo."
else
  warn "$interface no muestra carrier activo. Revisa cable, robot encendido o puerto Ethernet."
fi

if [[ -n "$host_cidr" ]]; then
  if host_cidr_is_present; then
    pass "$host_cidr ya esta en $interface."
  elif [[ "$configure_network" == "true" ]]; then
    host_cidr_added="true"
    write_manifest "$manifest_path"
    if run_root ip addr add "$host_cidr" dev "$interface"; then
      pass "IP temporal anadida por esta sesion: $host_cidr en $interface."
    else
      host_cidr_added="false"
      write_manifest "$manifest_path"
      fail "No se pudo anadir la IP temporal: $host_cidr"
    fi
  else
    warn "Falta $host_cidr en $interface. Auditoria sin cambios: usa --configure para anadirla temporalmente."
  fi
fi

if [[ "$open_ufw" == "true" ]]; then
  if ! command -v ufw >/dev/null 2>&1; then
    fail "UFW no esta disponible; no se aplicaron reglas."
  else
    phase "Reglas UFW reversibles para $interface"
    for rule in multicast-in multicast-out robot-in robot-out; do
      if [[ "$rule" == robot-* && -z "$robot_network" ]]; then
        warn "No se pudo deducir la red del robot; se omite $rule."
        continue
      fi
      ufw_rules_added+=("$rule")
      write_manifest "$manifest_path"
      if ufw_rule_command allow "$rule"; then
        pass "Regla UFW propia anadida: $rule"
      else
        last_rule_index=$((${#ufw_rules_added[@]} - 1))
        unset "ufw_rules_added[$last_rule_index]"
        write_manifest "$manifest_path"
        fail "No se pudo anadir la regla UFW: $rule"
      fi
    done
    run_root ufw reload || fail "No se pudo recargar UFW."
  fi
fi

# shellcheck disable=SC1091
source "$repo_root/scripts/source_unitree_go2_env.sh"
export ROS_DOMAIN_ID="$domain_id"
unset ROS_LOCALHOST_ONLY
export RMW_IMPLEMENTATION="${RMW_IMPLEMENTATION:-rmw_cyclonedds_cpp}"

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
Modo NIC/UFW:     $([[ "$configure_network" == "true" ]] && echo configuracion-explicita || echo auditoria-read-only)
Host CIDR:        ${host_cidr:-no configurado por script}
Robot IPs:        ${robot_ips[*]:-no indicadas}
ROS_DOMAIN_ID:    $ROS_DOMAIN_ID
RMW:              ${RMW_IMPLEMENTATION:-<unset>}
CYCLONEDDS_URI:   ${CYCLONEDDS_URI:-}
ROS_LOCALHOST_ONLY:${ROS_LOCALHOST_ONLY:-<unset>}
Manifiesto:       ${manifest_path:-no aplica}
Logs:             $BOOTSTRAP_LOG_DIR
EOF

write_summary_files "$repo_root/var/host_audit/latest" "go2_ethernet_summary"
bootstrap_exit_code
exit $?
