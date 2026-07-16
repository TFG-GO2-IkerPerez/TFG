#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

go2_lab_env="${TFG_ROS_LAB_ENV:-$HOME/.config/tfg/ros_lab.env}"
if [[ -f "$go2_lab_env" ]]; then
  # shellcheck disable=SC1090
  source "$go2_lab_env"
fi

command_name="${1:-help}"
if [[ $# -gt 0 ]]; then
  shift
fi
if [[ "$command_name" == "-h" || "$command_name" == "--help" ]]; then
  command_name="help"
fi

interface="${TFG_GO2_INTERFACE:-}"
backend="${VOICE_GATEWAY_DEMO_BACKEND:-whisper}"
gate_report="${TFG_GO2_GATE_REPORT_PATH:-$repo_root/var/go2_lab_safe/gate_evidence/report_latest.json}"
gate_profile="HARDWARE_SAFE_LAB"
target_mode="${TFG_TARGET_MODE:-}"
confirmed_readonly="no"
timeout_seconds="${TFG_GO2_STATIC_TIMEOUT:-6}"
domain_id="${ROS_DOMAIN_ID:-0}"
open_ufw="no"
headless="no"
open_browser="yes"
run_probe="yes"
static_preflight="yes"
static_configure="no"
static_ping="yes"
static_require_pass="no"

usage() {
  cat <<EOF
Uso:
  ./scripts/go2_lab_day.sh COMANDO [opciones]

Comandos:
  prepare             Ensayo sin robot + marcadores/checklist locales.
  offline-release     Valida toda la capa HRI sin robot ni GUI.
  rehearsal           Valida HARDWARE_SAFE_LAB sin robot conectado.
  gates-init          Inicia registro presencial append-only sin activar control.
  gates-report        Resume evidencias presenciales; nunca activa publishers.
  stop-protocol       Genera checklist para homologar parada fisica.
  review              Informe integrado de readiness Go2.
  assets              Genera ArUco/checklist locales.
  preflight           Auditoria Ethernet/DDS; --configure autoriza cambios reversibles.
  static-readiness    Auditoria real de solo lectura contra Go2 conectado.
  bridge-preflight    Valida gates/config SDK2 local sin cargar ROS ni abrir red.
  record-readonly     Graba solo topicos Go2 de observabilidad visibles.
  voice               Abre panel de voz seguro sin movimiento real.
  session             readiness estricto + voz; preflight salvo con --no-preflight.
  stop                Para gateway/visualizadores de laboratorio.
  status              Muestra ultimos logs conocidos.
  help                Muestra esta ayuda.

Opciones:
  --interface IFACE      Interfaz Ethernet Go2. Obligatoria para voice/session.
  --backend BACKEND      mock|whisper|openai para voice/session. Default: $backend
  --gate-report PATH     Informe HARDWARE_SAFE_LAB para voice/session.
  --profile PROFILE      Perfil para gates-init/gates-report. Default: $gate_profile
  --target-mode PROFILE  Perfil actuante para bridge-preflight.
  --confirm-readonly     Confirma explicitamente una sesion sin actuacion fisica.
  --timeout SEGUNDOS     Timeout corto de probes ROS2. Default: $timeout_seconds
  --domain ID            ROS_DOMAIN_ID. Default: $domain_id
  --open-ufw             Con --configure, abre reglas UFW reversibles.
  --no-open-ufw          No intenta abrir multicast UFW (default).
  --configure            Autoriza cambios de NIC/IP para preflight/static-readiness.
  --no-preflight         Reenvia a static-readiness: no reconfigura IP/UFW/DDS.
  --no-ping              Reenvia a static-readiness: no comprueba IPs del Go2.
  --headless             No abre navegador/RViz en voice/session.
  --no-browser           No abre navegador en voice/session.
  --no-probe             Solo static-readiness; voice/session exigen telemetria fresca.
  --require-pass         Reenvia a static-readiness: WARN no vale como readiness operativo.

Garantia:
  Este lanzador no habilita movimiento real. Para micro-movimientos futuros
  sigue siendo obligatorio activar otra fase y validar parada real.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --interface)
      interface="${2:?Falta interfaz}"
      shift 2
      ;;
    --backend)
      backend="${2:?Falta backend}"
      shift 2
      ;;
    --gate-report)
      gate_report="${2:?Falta gate report}"
      shift 2
      ;;
    --profile)
      gate_profile="${2:?Falta perfil}"
      shift 2
      ;;
    --target-mode)
      target_mode="${2:?Falta perfil actuante}"
      shift 2
      ;;
    --confirm-readonly)
      confirmed_readonly="yes"
      shift
      ;;
    --timeout)
      timeout_seconds="${2:?Falta timeout}"
      shift 2
      ;;
    --domain)
      domain_id="${2:?Falta dominio}"
      shift 2
      ;;
    --no-open-ufw)
      open_ufw="no"
      shift
      ;;
    --open-ufw)
      open_ufw="yes"
      shift
      ;;
    --configure)
      static_configure="yes"
      shift
      ;;
    --no-preflight)
      static_preflight="no"
      static_configure="no"
      shift
      ;;
    --no-ping)
      static_ping="no"
      shift
      ;;
    --headless)
      headless="yes"
      open_browser="no"
      shift
      ;;
    --no-browser)
      open_browser="no"
      shift
      ;;
    --no-probe)
      run_probe="no"
      shift
      ;;
    --require-pass)
      static_require_pass="yes"
      shift
      ;;
    -h|--help)
      command_name="help"
      shift
      ;;
    *)
      echo "Argumento no reconocido: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

if [[ ! "$domain_id" =~ ^[0-9]{1,3}$ ]] || ((10#$domain_id > 232)); then
  echo "ROS_DOMAIN_ID debe ser un entero entre 0 y 232: $domain_id" >&2
  exit 2
fi
domain_id="$((10#$domain_id))"
export ROS_DOMAIN_ID="$domain_id"
if [[ "$open_ufw" == "yes" && "$static_configure" != "yes" ]]; then
  echo "--open-ufw requiere --configure; la jornada no modifica UFW por defecto." >&2
  exit 2
fi

phase() {
  printf '\n[TFG] %s\n' "$*"
}

confirm_readonly_session() {
  phase "Confirmacion de sesion Go2 sin actuacion"
  cat <<EOF
Requisitos: interfaz Ethernet real, gate report HARDWARE_SAFE_LAB completo,
telemetria fresca y operador presente. El launcher fuerza movimiento, Nav2,
brazo y perfil full a 0; usa audit_log y no arranca publishers de control.
Interfaz:   ${interface:-NO CONFIGURADA}
Gate report: $gate_report
EOF
  if [[ -z "$interface" ]]; then
    echo "[FAIL] Configura TFG_GO2_INTERFACE o usa --interface IFACE." >&2
    return 1
  fi
  if [[ ! -f "$gate_report" ]]; then
    echo "[FAIL] Falta el gate report: $gate_report" >&2
    echo "[INFO] Ejecuta gates-init, registra evidencias y genera gates-report." >&2
    return 1
  fi
  if [[ "$run_probe" == "no" ]]; then
    echo "[FAIL] voice/session no permiten --no-probe: la telemetria es obligatoria." >&2
    return 1
  fi
  if [[ "$confirmed_readonly" == "yes" ]]; then
    return 0
  fi
  if [[ ! -t 0 ]]; then
    echo "[FAIL] Falta confirmacion. Usa --confirm-readonly solo tras revisar los requisitos." >&2
    return 1
  fi
  local response=""
  read -r -p "Escribe SOLO LECTURA para continuar: " response
  if [[ "$response" != "SOLO LECTURA" ]]; then
    echo "[FAIL] Confirmacion incorrecta; jornada cancelada." >&2
    return 1
  fi
  confirmed_readonly="yes"
}

run_assets() {
  phase "Preparando assets portables"
  "$repo_root/scripts/prepare_go2_lab_safe_assets.sh"
}

run_offline_release() {
  phase "Gate HRI offline"
  "$repo_root/scripts/validate_hri_offline_release.sh"
}

run_ros_offline_workspace_bridge_gate() {
  phase "Gate ROS offline de workspace y command bridge"
  local evidence_root="${TFG_GO2_ROS_OFFLINE_EVIDENCE_ROOT:-$repo_root/var/go2_lab_safe/ros_offline_release}"
  local evidence_dir
  evidence_dir="$evidence_root/$(date -u +%Y%m%d-%H%M%S)-$$"
  mkdir -p "$evidence_root"
  "$repo_root/scripts/validate_simulation_release.sh" \
    --ros-offline-only \
    --output "$evidence_dir"
}

run_rehearsal() {
  phase "Ensayo seguro sin robot"
  "$repo_root/scripts/smoke_go2_lab_safe_rehearsal.sh"
}

run_gates_init() {
  phase "Registro presencial de gates Go2"
  local session_id="${TFG_GO2_GATE_SESSION:-go2-lab-$(date '+%Y%m%d-%H%M%S')}"
  local operator="${TFG_GO2_GATE_OPERATOR:-${USER:-operator}}"
  "$repo_root/scripts/go2_lab_gate_evidence.sh" init \
    --session "$session_id" \
    --operator "$operator" \
    --profile "$gate_profile" \
    --note "Sesion presencial iniciada desde go2_lab_day.sh"
  printf '[INFO] Usa TFG_GO2_GATE_SESSION=%s para registrar y consultar evidencia.\n' "$session_id"
}

run_gates_report() {
  phase "Resumen de gates Go2"
  local args=(report --profile "$gate_profile")
  if [[ -n "${TFG_GO2_GATE_SESSION:-}" ]]; then
    args+=(--session "$TFG_GO2_GATE_SESSION")
  fi
  "$repo_root/scripts/go2_lab_gate_evidence.sh" "${args[@]}"
}

run_stop_protocol() {
  phase "Checklist parada fisica Go2"
  "$repo_root/scripts/prepare_go2_physical_stop_protocol.sh"
}

run_review() {
  phase "Informe integrado readiness Go2"
  if [[ -n "${TFG_GO2_GATE_SESSION:-}" ]]; then
    "$repo_root/scripts/go2_lab_readiness_report.sh" --session "$TFG_GO2_GATE_SESSION"
  else
    "$repo_root/scripts/go2_lab_readiness_report.sh"
  fi
}

run_preflight() {
  phase "Preflight Ethernet/DDS"
  local args=(--interface "$interface" --domain "$domain_id" --timeout "$timeout_seconds")
  if [[ "$static_configure" == "yes" ]]; then
    args+=(--configure)
  fi
  if [[ "$open_ufw" == "yes" ]]; then
    args+=(--open-ufw)
  fi
  "$repo_root/scripts/preflight_go2_ethernet.sh" "${args[@]}"
}

run_static_readiness() {
  phase "Auditoria Go2 real solo lectura"
  local args=(--interface "$interface" --domain "$domain_id" --timeout "$timeout_seconds")
  if [[ "$static_configure" == "yes" ]]; then
    run_preflight
    args+=(--no-preflight)
  else
    args+=(--no-preflight)
  fi
  if [[ "$open_ufw" == "no" ]]; then
    args+=(--no-open-ufw)
  fi
  if [[ "$static_ping" == "no" ]]; then
    args+=(--no-ping)
  fi
  if [[ "$run_probe" == "no" ]]; then
    args+=(--no-probe)
  fi
  if [[ "$static_require_pass" == "yes" ]]; then
    args+=(--require-pass)
  fi
  "$repo_root/scripts/go2_lab_static_readiness.sh" "${args[@]}"
}

run_bridge_preflight() {
  phase "Preflight SDK2 local sin ROS ni red"
  if [[ -z "$target_mode" ]]; then
    echo "[FAIL] bridge-preflight exige --target-mode actuante." >&2
    return 2
  fi
  "$repo_root/scripts/go2_lab_static_readiness.sh" \
    --bridge-preflight \
    --interface "$interface" \
    --domain "$domain_id" \
    --gate-report "$gate_report" \
    --target-mode "$target_mode"
}

run_record_readonly() {
  phase "Rosbag Go2 de observabilidad read-only"
  if [[ -z "$interface" ]]; then
    echo "[FAIL] record-readonly exige --interface IFACE o TFG_GO2_INTERFACE." >&2
    return 2
  fi
  TFG_GO2_INTERFACE="$interface" ROS_DOMAIN_ID="$domain_id" \
    "$repo_root/scripts/record_go2_lab_observability.sh" \
      --interface "$interface" \
      --domain "$domain_id"
}

run_voice() {
  confirm_readonly_session
  phase "Panel Go2 laboratorio seguro"
  local args=(
    --interface "$interface"
    --backend "$backend"
    --gate-report "$gate_report"
    --confirm-readonly
  )
  if [[ "$headless" == "yes" ]]; then
    args+=(--headless)
  elif [[ "$open_browser" == "no" ]]; then
    args+=(--no-browser)
  fi
  if [[ "$open_ufw" == "no" ]]; then
    args+=(--no-open-ufw)
  fi
  "$repo_root/scripts/run_go2_lab_safe_voice.sh" "${args[@]}"
}

run_status() {
  phase "Estado de logs Go2 lab"
  for file in \
    "$repo_root/var/go2_lab_safe/rehearsal_latest.txt" \
    "$repo_root/var/go2_lab_safe/latest_path.txt" \
    "$repo_root/var/go2_lab_safe/static_readiness_latest.txt"; do
    if [[ -f "$file" ]]; then
      printf '%s -> %s\n' "$file" "$(cat "$file")"
    else
      printf '%s -> pendiente\n' "$file"
    fi
  done
  if command -v curl >/dev/null 2>&1 && curl -fsS http://127.0.0.1:8000/api/health >/tmp/tfg_go2_lab_health.json 2>/dev/null; then
    printf '\nGateway local activo:\n'
    cat /tmp/tfg_go2_lab_health.json
    printf '\n'
  else
    printf '\nGateway local no detectado en http://127.0.0.1:8000.\n'
  fi
}

case "$command_name" in
  prepare)
    run_offline_release
    run_ros_offline_workspace_bridge_gate
    run_rehearsal
    run_assets
    ;;
  rehearsal)
    run_rehearsal
    ;;
  gates-init)
    run_gates_init
    ;;
  gates-report)
    run_gates_report
    ;;
  stop-protocol)
    run_stop_protocol
    ;;
  review)
    run_review
    ;;
  offline-release)
    run_offline_release
    ;;
  assets)
    run_assets
    ;;
  preflight)
    run_preflight
    ;;
  static-readiness)
    run_static_readiness
    ;;
  bridge-preflight)
    run_bridge_preflight
    ;;
  record-readonly)
    run_record_readonly
    ;;
  voice)
    run_voice
    ;;
  session)
    confirm_readonly_session
    run_offline_release
    if [[ "$static_preflight" == "yes" ]]; then
      run_preflight
      static_preflight="no"
      static_configure="no"
    else
      phase "Preflight omitido por peticion explicita; no se modifica red/UFW"
    fi
    static_require_pass="yes"
    run_static_readiness
    phase "Arrancando voz segura sin repetir preflight"
    session_voice_args=(
      --interface "$interface"
      --backend "$backend"
      --gate-report "$gate_report"
      --confirm-readonly
      --no-preflight
      --skip-offline-release
    )
    if [[ "$headless" == "yes" ]]; then
      session_voice_args+=(--headless)
    elif [[ "$open_browser" == "no" ]]; then
      session_voice_args+=(--no-browser)
    fi
    if [[ "$open_ufw" == "no" ]]; then
      session_voice_args+=(--no-open-ufw)
    fi
    "$repo_root/scripts/run_go2_lab_safe_voice.sh" "${session_voice_args[@]}"
    ;;
  stop)
    "$repo_root/scripts/stop_go2_lab_safe_voice.sh"
    ;;
  status)
    run_status
    ;;
  help|"")
    usage
    ;;
  *)
    echo "Comando no reconocido: $command_name" >&2
    usage >&2
    exit 2
    ;;
esac
