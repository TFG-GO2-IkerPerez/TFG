#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
contract_path="$repo_root/config/lab/go2_real_adapter_contract.json"

go2_lab_env="${TFG_ROS_LAB_ENV:-$HOME/.config/tfg/ros_lab.env}"
if [[ -f "$go2_lab_env" ]]; then
  # shellcheck disable=SC1090
  source "$go2_lab_env"
fi

interface="${TFG_GO2_INTERFACE:-enp2s0}"
timeout_seconds="${TFG_GO2_STATIC_TIMEOUT:-6}"
domain_id="${ROS_DOMAIN_ID:-0}"
run_preflight="yes"
open_ufw="yes"
run_probe="yes"
run_ping="yes"
require_pass="no"

python_bin="${PYTHON:-$repo_root/.venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then
  python_bin="python3"
fi

usage() {
  cat <<EOF
Uso:
  ./scripts/go2_lab_static_readiness.sh [opciones]

Opciones:
  --interface IFACE      Interfaz Ethernet conectada al Go2. Default: $interface
  --timeout SEGUNDOS     Timeout corto para consultas ROS2. Default: $timeout_seconds
  --domain ID            ROS_DOMAIN_ID del Go2. Default: $domain_id
  --no-preflight         No configura IP/UFW/DDS; solo audita el entorno actual.
  --no-open-ufw          No solicita reglas UFW multicast/unicast.
  --no-ping              No comprueba IPs conocidas del Go2.
  --no-probe             No ejecuta probe_go2_observability.sh.
  --require-pass         Devuelve error si el resultado contiene WARN.

Garantia:
  Este script es SOLO LECTURA respecto al robot. No publica /cmd_vel, no llama
  a servicios de movimiento y no toca CPU/memoria interna del Go2.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --interface)
      interface="${2:?Falta interfaz}"
      shift 2
      ;;
    --timeout)
      timeout_seconds="${2:?Falta timeout}"
      shift 2
      ;;
    --domain)
      domain_id="${2:?Falta dominio}"
      shift 2
      ;;
    --no-preflight)
      run_preflight="no"
      shift
      ;;
    --no-open-ufw)
      open_ufw="no"
      shift
      ;;
    --no-ping)
      run_ping="no"
      shift
      ;;
    --no-probe)
      run_probe="no"
      shift
      ;;
    --require-pass)
      require_pass="yes"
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

timestamp="$(date '+%Y%m%d-%H%M%S')"
evidence_root="$repo_root/var/go2_lab_safe"
mkdir -p "$evidence_root"
log_dir="$(mktemp -d "$evidence_root/static_readiness_${timestamp}_XXXXXX")"
latest_file="$repo_root/var/go2_lab_safe/static_readiness_latest.txt"
printf '%s\n' "$log_dir" >"$latest_file"

pass_count=0
warn_count=0
fail_count=0

phase() {
  printf '\n[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"
}

pass() {
  pass_count=$((pass_count + 1))
  printf '[PASS] %s\n' "$*"
}

warn() {
  warn_count=$((warn_count + 1))
  printf '[WARN] %s\n' "$*"
}

fail_soft() {
  fail_count=$((fail_count + 1))
  printf '[FAIL] %s\n' "$*"
}

run_timeout() {
  local output_file="$1"
  shift
  timeout -s INT -k 2 "$timeout_seconds" "$@" >"$output_file" 2>&1
}

topic_exists() {
  local topic="$1"
  grep -Fxq "$topic" "$log_dir/topics.txt"
}

write_report() {
  local status="$1"
  cat >"$log_dir/summary.txt" <<EOF
Go2 static readiness
status=$status
interface=$interface
ros_domain_id=$domain_id
rmw=${RMW_IMPLEMENTATION:-unset}
cyclonedds_uri=${CYCLONEDDS_URI:-unset}
ros_localhost_only=${ROS_LOCALHOST_ONLY:-unset}
pass=$pass_count
warn=$warn_count
fail=$fail_count
require_pass=$require_pass
logs=$log_dir

Notas:
- Script solo lectura: no envia movimiento real.
- Si algun topico falta, no implica fallo del robot; indica que esa capacidad no esta exportada en esta sesion.
- La fase de micro-movimientos reales requiere otro paso de habilitacion y validacion con supervisor.
EOF
}

phase "Go2 static readiness: comprobaciones sin movimiento"
echo "Repo:      $repo_root"
echo "Interfaz: $interface"
echo "Logs:      $log_dir"
echo "Dominio:   $domain_id"

if [[ "$run_preflight" == "yes" ]]; then
  phase "Preflight Ethernet/DDS"
  preflight_args=(--interface "$interface" --domain "$domain_id" --timeout "$timeout_seconds")
  if [[ "$open_ufw" == "yes" ]]; then
    preflight_args=(--open-ufw "${preflight_args[@]}")
  fi
  if "$repo_root/scripts/preflight_go2_ethernet.sh" "${preflight_args[@]}" >"$log_dir/preflight.log" 2>&1; then
    pass "preflight_go2_ethernet completado."
  else
    warn "preflight_go2_ethernet no completo. Revisa $log_dir/preflight.log"
  fi
else
  warn "Preflight omitido por --no-preflight."
fi

phase "Entorno ROS/Unitree"
# shellcheck disable=SC1091
source "$repo_root/scripts/source_unitree_go2_env.sh"
export ROS_DOMAIN_ID="$domain_id"
unset ROS_LOCALHOST_ONLY
export RMW_IMPLEMENTATION=rmw_cyclonedds_cpp

{
  echo "ROS_DOMAIN_ID=${ROS_DOMAIN_ID:-unset}"
  echo "RMW_IMPLEMENTATION=${RMW_IMPLEMENTATION:-unset}"
  echo "CYCLONEDDS_URI=${CYCLONEDDS_URI:-unset}"
  echo "ROS_LOCALHOST_ONLY=${ROS_LOCALHOST_ONLY:-unset}"
  echo "TFG_UNITREE_ROS2_SETUP_LOADED=${TFG_UNITREE_ROS2_SETUP_LOADED:-unset}"
  echo "TFG_UNITREE_ROS2_SETUP_MISSING=${TFG_UNITREE_ROS2_SETUP_MISSING:-unset}"
  command -v ros2 || true
} | tee "$log_dir/env.txt"

if [[ "${RMW_IMPLEMENTATION:-}" == "rmw_cyclonedds_cpp" ]]; then
  pass "CycloneDDS activo."
else
  fail_soft "RMW no es CycloneDDS."
fi

if [[ -z "${ROS_LOCALHOST_ONLY:-}" || "${ROS_LOCALHOST_ONLY:-0}" == "0" ]]; then
  pass "ROS_LOCALHOST_ONLY no bloquea red externa."
else
  fail_soft "ROS_LOCALHOST_ONLY esta activo; el host no descubrira el Go2 por red."
fi

if [[ -n "${TFG_UNITREE_ROS2_SETUP_LOADED:-}" ]]; then
  pass "Workspace Unitree ROS2 cargado."
else
  warn "Workspace Unitree ROS2 no cargado; puede faltar tipado de mensajes Go2 en el host."
fi

phase "Interfaz Ethernet y CycloneDDS"
if ip link show "$interface" >/dev/null 2>&1; then
  pass "La interfaz solicitada existe: $interface."
  ip -brief addr show "$interface" | tee "$log_dir/interface.txt"
  carrier_file="/sys/class/net/$interface/carrier"
  if [[ -f "$carrier_file" && "$(cat "$carrier_file" 2>/dev/null || echo 0)" == "1" ]]; then
    pass "$interface tiene carrier fisico."
  else
    warn "$interface no tiene carrier; conecta y enciende el Go2 antes de la sesion."
  fi
  if ip -4 addr show dev "$interface" | grep -Eq 'inet 192\.168\.123\.[0-9]+/'; then
    pass "$interface tiene una direccion en la red 192.168.123.0/24."
  else
    warn "$interface no tiene IP 192.168.123.x; el preflight debe configurarla."
  fi
else
  fail_soft "La interfaz solicitada no existe en este host: $interface."
  ip -brief link >"$log_dir/interfaces_available.txt" 2>&1 || true
fi

cyclonedds_path=""
if [[ "${CYCLONEDDS_URI:-}" == file://* ]]; then
  cyclonedds_path="${CYCLONEDDS_URI#file://}"
fi
if [[ -n "$cyclonedds_path" && -f "$cyclonedds_path" ]]; then
  cp "$cyclonedds_path" "$log_dir/cyclonedds.xml"
  if grep -Fq "name=\"$interface\"" "$cyclonedds_path"; then
    pass "CycloneDDS esta ligado a la interfaz solicitada."
  else
    fail_soft "CycloneDDS no esta ligado a $interface: $cyclonedds_path"
  fi
else
  fail_soft "CYCLONEDDS_URI no referencia un fichero local verificable."
fi

phase "Ping robot conocido"
if [[ "$run_ping" == "yes" ]]; then
  for robot_ip in ${TFG_GO2_ROBOT_IPS:-192.168.123.18 192.168.123.161}; do
    if ping -c 1 -W 2 "$robot_ip" >"$log_dir/ping_$robot_ip.txt" 2>&1; then
      pass "Ping OK a $robot_ip."
    else
      warn "Sin ping a $robot_ip. Revisa cable, IP de host o robot encendido."
    fi
  done
else
  warn "Ping robot omitido por --no-ping."
fi

phase "ROS graph de solo lectura"
if run_timeout "$log_dir/topics.txt" ros2 topic list && [[ -s "$log_dir/topics.txt" ]]; then
  pass "ros2 topic list devolvio datos."
else
  warn "ros2 topic list no devolvio datos en ${timeout_seconds}s."
  : >"$log_dir/topics.txt"
fi

if run_timeout "$log_dir/nodes.txt" ros2 node list && [[ -s "$log_dir/nodes.txt" ]]; then
  pass "ros2 node list devolvio datos."
else
  warn "ros2 node list no devolvio nodos en ${timeout_seconds}s."
  : >"$log_dir/nodes.txt"
fi

echo "Topics principales detectados:"
sed -n '1,80p' "$log_dir/topics.txt"

phase "Capacidades reales exportadas"
if ! "$python_bin" - "$contract_path" "$log_dir" <<'PY'
from __future__ import annotations

import json
import sys
from pathlib import Path


contract_path = Path(sys.argv[1])
log_dir = Path(sys.argv[2])
contract = json.loads(contract_path.read_text(encoding="utf-8"))

for field, filename in (
    ("observed_read_only_topics", "observed_read_only_topics.txt"),
    ("control_candidates_for_bridge", "control_candidates_for_bridge.txt"),
):
    topics = contract.get(field)
    if not isinstance(topics, list) or not topics:
        raise SystemExit(f"{field} debe ser una lista no vacia")
    if any(not isinstance(topic, str) or not topic.startswith("/") for topic in topics):
        raise SystemExit(f"{field} contiene un topic ROS invalido")
    if len(topics) != len(set(topics)):
        raise SystemExit(f"{field} contiene topics duplicados")
    (log_dir / filename).write_text("\n".join(topics) + "\n", encoding="utf-8")

(log_dir / "go2_real_adapter_contract_version.txt").write_text(
    str(contract["version"]) + "\n",
    encoding="utf-8",
)
PY
then
  fail_soft "No se pudo cargar el manifiesto protegido: $contract_path"
  write_report "FAIL"
  exit 1
fi

mapfile -t topics_readonly <"$log_dir/observed_read_only_topics.txt"
mapfile -t topics_control_candidates <"$log_dir/control_candidates_for_bridge.txt"
contract_version="$(<"$log_dir/go2_real_adapter_contract_version.txt")"
pass "Contrato Go2 protegido cargado: $contract_version"

for topic in "${topics_readonly[@]}"; do
  if topic_exists "$topic"; then
    pass "Lectura visible: $topic"
    ros2 topic info -v "$topic" >"$log_dir/topic_info_${topic//\//_}.txt" 2>&1 || true
  else
    warn "Lectura no visible ahora: $topic"
  fi
done

for topic in "${topics_control_candidates[@]}"; do
  if topic_exists "$topic"; then
    warn "Canal candidato de control visible, NO usado por este script: $topic"
    ros2 topic info -v "$topic" >"$log_dir/topic_info_${topic//\//_}.txt" 2>&1 || true
  else
    warn "Canal candidato de control no visible ahora: $topic"
  fi
done

phase "Catalogo WebRTC verificado (referencia read-only)"
if "$python_bin" "$repo_root/tools/go2_webrtc_preflight.py" >"$log_dir/webrtc_catalog.json" 2>&1; then
  pass "Catalogo WebRTC coherente (control no publicable directo). Ver $log_dir/webrtc_catalog.json"
else
  warn "Catalogo WebRTC con incidencias. Revisa $log_dir/webrtc_catalog.json"
fi

phase "Probe especializado host-only"
if [[ "$run_probe" == "yes" ]]; then
  if "$repo_root/scripts/probe_go2_observability.sh" --interface "$interface" --timeout "$timeout_seconds" --domain "$domain_id" \
    >"$log_dir/probe_go2_observability.log" 2>&1; then
    pass "probe_go2_observability completado."
  else
    warn "probe_go2_observability no completo. Revisa $log_dir/probe_go2_observability.log"
  fi
else
  warn "Probe especializado omitido por --no-probe."
fi

phase "Comandos prohibidos en esta fase"
tee "$log_dir/blocked_motion_policy.txt" <<'EOF'
No ejecutar en HARDWARE_SAFE_LAB:
- ros2 topic pub /cmd_vel ...
- ros2 action send_goal /navigate_to_pose ...
- ros2 topic pub /api/sport/request ...
- ros2 topic pub /arm_Command ...

Permitido:
- ros2 topic list/info/echo sobre topicos de lectura.
- rosbag2 de observabilidad.
- panel de voz en modo HARDWARE con TFG_GO2_REAL_MOTION_ENABLE=0.
- snapshot/camara si el bridge host-only esta activo.

Para micro-movimiento real futuro:
- usar TFG_GO2_REAL_MOTION_ENABLE=1 solo con supervisor presente.
- mantener TFG_GO2_COMMAND_TRANSPORT=audit_log hasta validar el puente ROS.
EOF

status="PASS"
if (( fail_count > 0 )); then
  status="FAIL"
elif (( warn_count > 0 )); then
  status="WARN"
fi

write_report "$status"

phase "Resumen"
cat "$log_dir/summary.txt"
echo
if [[ "$status" == "FAIL" || ( "$require_pass" == "yes" && "$status" != "PASS" ) ]]; then
  exit 1
fi
exit 0
