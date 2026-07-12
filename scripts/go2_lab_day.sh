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

interface="${TFG_GO2_INTERFACE:-enp2s0}"
backend="${VOICE_GATEWAY_DEMO_BACKEND:-whisper}"
timeout_seconds="${TFG_GO2_STATIC_TIMEOUT:-6}"
domain_id="${ROS_DOMAIN_ID:-0}"
open_ufw="yes"
headless="no"
open_browser="yes"
run_probe="yes"
static_preflight="yes"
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
  preflight           Configura Ethernet/DDS y comprueba discovery basico.
  static-readiness    Auditoria real de solo lectura contra Go2 conectado.
  record-readonly     Graba solo topicos Go2 de observabilidad visibles.
  voice               Abre panel de voz seguro sin movimiento real.
  session             preflight + static-readiness estricto + voz sin repetir preflight.
  stop                Para gateway/visualizadores de laboratorio.
  status              Muestra ultimos logs conocidos.
  help                Muestra esta ayuda.

Opciones:
  --interface IFACE      Interfaz Ethernet Go2. Default: $interface
  --backend BACKEND      mock|whisper|openai para voice/session. Default: $backend
  --timeout SEGUNDOS     Timeout corto de probes ROS2. Default: $timeout_seconds
  --domain ID            ROS_DOMAIN_ID. Default: $domain_id
  --no-open-ufw          No intenta abrir multicast UFW.
  --no-preflight         Reenvia a static-readiness: no reconfigura IP/UFW/DDS.
  --no-ping              Reenvia a static-readiness: no comprueba IPs del Go2.
  --headless             No abre navegador/RViz en voice/session.
  --no-browser           No abre navegador en voice/session.
  --no-probe             No ejecuta probe de observabilidad en voice/session/static-readiness.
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
    --no-preflight)
      static_preflight="no"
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

phase() {
  printf '\n[TFG] %s\n' "$*"
}

run_assets() {
  phase "Preparando assets portables"
  "$repo_root/scripts/prepare_go2_lab_safe_assets.sh"
}

run_offline_release() {
  phase "Gate HRI offline"
  "$repo_root/scripts/validate_hri_offline_release.sh"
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
    --note "Sesion presencial iniciada desde go2_lab_day.sh"
  printf '[INFO] Usa TFG_GO2_GATE_SESSION=%s para registrar y consultar evidencia.\n' "$session_id"
}

run_gates_report() {
  phase "Resumen de gates Go2"
  if [[ -n "${TFG_GO2_GATE_SESSION:-}" ]]; then
    "$repo_root/scripts/go2_lab_gate_evidence.sh" report --session "$TFG_GO2_GATE_SESSION"
  else
    "$repo_root/scripts/go2_lab_gate_evidence.sh" report
  fi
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
  if [[ "$open_ufw" == "yes" ]]; then
    args=(--open-ufw "${args[@]}")
  fi
  "$repo_root/scripts/preflight_go2_ethernet.sh" "${args[@]}"
}

run_static_readiness() {
  phase "Auditoria Go2 real solo lectura"
  local args=(--interface "$interface" --domain "$domain_id" --timeout "$timeout_seconds")
  if [[ "$static_preflight" == "no" ]]; then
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

run_record_readonly() {
  phase "Rosbag Go2 de observabilidad read-only"
  "$repo_root/scripts/record_go2_lab_observability.sh"
}

run_voice() {
  phase "Panel Go2 laboratorio seguro"
  local args=(--interface "$interface" --backend "$backend")
  if [[ "$headless" == "yes" ]]; then
    args+=(--headless)
  elif [[ "$open_browser" == "no" ]]; then
    args+=(--no-browser)
  fi
  if [[ "$run_probe" == "no" ]]; then
    args+=(--no-probe)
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
  record-readonly)
    run_record_readonly
    ;;
  voice)
    run_voice
    ;;
  session)
    run_offline_release
    run_preflight
    static_preflight="no"
    static_require_pass="yes"
    run_static_readiness
    phase "Arrancando voz segura sin repetir preflight"
    session_voice_args=(--interface "$interface" --backend "$backend" --no-preflight --skip-offline-release)
    if [[ "$headless" == "yes" ]]; then
      session_voice_args+=(--headless)
    elif [[ "$open_browser" == "no" ]]; then
      session_voice_args+=(--no-browser)
    fi
    if [[ "$run_probe" == "no" ]]; then
      session_voice_args+=(--no-probe)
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
