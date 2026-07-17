#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# shellcheck disable=SC1091
source "$repo_root/scripts/lib/bootstrap_common.sh"

command_name="${1:-validate}"
if [[ $# -gt 0 ]]; then
  shift
fi

headless="auto"
gui_local="false"
smoke_timeout="${TFG_WORKSTATION_SMOKE_TIMEOUT:-45}"
nvidia_mode="${TFG_NVIDIA_MODE:-auto-safe}"
tailscale_login_timeout="${TFG_TAILSCALE_LOGIN_TIMEOUT:-120}"
apply_firewall="false"
confirm_firewall="false"

usage() {
  cat <<EOF
Uso:
  ./scripts/tfg_ubuntu_workstation.sh setup|validate|smoke|all [opciones]

Sin comando ejecuta validate (solo comprobaciones).

Opciones:
  --headless                 No abre GUI. Es el modo recomendado por SSH.
  --gui-local                Incluye smokes graficos. Usar solo en escritorio Ubuntu.
  --smoke-timeout SEGUNDOS   Timeout base para smokes largos. Default: $smoke_timeout
  --nvidia-mode MODO         auto-safe o prepare-only. Default: $nvidia_mode
  --tailscale-timeout SEG    Timeout de login interactivo Tailscale. Default: $tailscale_login_timeout
  --apply-firewall           Solicita reglas UFW durante setup/all.
  --confirm-firewall         Confirma esa mutacion no interactiva; exige --apply-firewall.

Contratos:
  - No edita GRUB.
  - No fuerza reinicio.
  - No exige Tailscale autenticado si no hay TAILSCALE_AUTHKEY.
  - No abre GUI por SSH salvo que se pida --gui-local desde una sesion grafica real.
  - setup/all solo inspeccionan UFW salvo que se pasen ambos flags de firewall.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --headless)
      headless="true"
      gui_local="false"
      shift
      ;;
    --gui-local)
      headless="false"
      gui_local="true"
      shift
      ;;
    --smoke-timeout)
      [[ $# -ge 2 ]] || { echo "Falta valor para --smoke-timeout" >&2; exit 1; }
      smoke_timeout="$2"
      shift 2
      ;;
    --nvidia-mode)
      [[ $# -ge 2 ]] || { echo "Falta valor para --nvidia-mode" >&2; exit 1; }
      nvidia_mode="$2"
      shift 2
      ;;
    --tailscale-timeout)
      [[ $# -ge 2 ]] || { echo "Falta valor para --tailscale-timeout" >&2; exit 1; }
      tailscale_login_timeout="$2"
      shift 2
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
      echo "Opcion no soportada: $1" >&2
      usage >&2
      exit 1
      ;;
  esac
done

case "$command_name" in
  setup|validate|smoke|all) ;;
  -h|--help)
    usage
    exit 0
    ;;
  *)
    echo "Comando no soportado: $command_name" >&2
    usage >&2
    exit 1
    ;;
esac

if [[ "$confirm_firewall" == "true" && "$apply_firewall" != "true" ]]; then
  echo "--confirm-firewall exige --apply-firewall." >&2
  exit 1
fi
if [[ "$apply_firewall" == "true" && "$confirm_firewall" != "true" ]]; then
  echo "La aplicacion UFW desde este orquestador exige --apply-firewall --confirm-firewall." >&2
  exit 1
fi
if [[ "$apply_firewall" == "true" && "$command_name" != "setup" && "$command_name" != "all" ]]; then
  echo "Los flags de firewall solo son validos con setup o all." >&2
  exit 1
fi

if [[ "$nvidia_mode" != "auto-safe" && "$nvidia_mode" != "prepare-only" ]]; then
  echo "Modo NVIDIA no soportado: $nvidia_mode" >&2
  exit 1
fi

if [[ "$headless" == "auto" ]]; then
  if [[ -n "${SSH_CONNECTION:-}" || -n "${SSH_TTY:-}" ]]; then
    headless="true"
  elif [[ -z "${DISPLAY:-}" && -z "${WAYLAND_DISPLAY:-}" ]]; then
    headless="true"
  else
    headless="false"
  fi
fi

prepare_log_dir "$repo_root/var/workstation_logs"
mkdir -p "$repo_root/var/host_audit/latest"

require_ubuntu_native() {
  if [[ "$(uname -s)" != "Linux" ]]; then
    fail "Este orquestador es solo para Ubuntu nativo."
    return 1
  fi
  if [[ ! -f /etc/os-release ]]; then
    fail "No existe /etc/os-release."
    return 1
  fi
  # shellcheck disable=SC1091
  . /etc/os-release
  if [[ "${ID:-}" != "ubuntu" || "${VERSION_ID:-}" != "22.04" ]]; then
    fail "Este orquestador exige Ubuntu 22.04. Detectado: ${PRETTY_NAME:-desconocido}."
    return 1
  fi
  if grep -qiE "(microsoft|wsl)" /proc/version 2>/dev/null; then
    fail "Este orquestador es para Ubuntu nativo, no WSL."
    return 1
  fi
}

setup_workstation() {
  local -a ros_sim_network_args=(--auto --check-only)
  if [[ "$apply_firewall" == "true" ]]; then
    ros_sim_network_args=(--auto --apply-firewall --confirm-firewall)
  fi

  require_ubuntu_native
  run_step "update_host_repos" "$repo_root/scripts/update_host_repos.sh"
  run_step "bootstrap_native_tfg" "$repo_root/scripts/bootstrap_native_tfg.sh"
  run_step "bootstrap_ubuntu_tailscale" "$repo_root/scripts/bootstrap_ubuntu_tailscale.sh" --login-timeout "$tailscale_login_timeout"
  run_step "bootstrap_ubuntu_nvidia" "$repo_root/scripts/bootstrap_ubuntu_nvidia.sh" --mode "$nvidia_mode"
  run_step "bootstrap_ubuntu_robotics_tools" "$repo_root/scripts/bootstrap_ubuntu_robotics_tools.sh"
  run_step "bootstrap_ubuntu_tts_piper" "$repo_root/scripts/bootstrap_ubuntu_tts_piper.sh"
  run_step "configure_ros_sim_network" "$repo_root/scripts/configure_ros_sim_network.sh" "${ros_sim_network_args[@]}"
  run_step "bootstrap_go2_camera_host" "$repo_root/scripts/bootstrap_go2_camera_host.sh"
  run_step "install_ubuntu_desktop_launchers" "$repo_root/scripts/install_ubuntu_desktop_launchers.sh"
  run_step "install_v2_visualizacion_desktop" "$repo_root/scripts/install_v2_visualizacion_desktop.sh"
  run_step "configure_ros_lab_network" "$repo_root/scripts/configure_ros_lab_network.sh" --auto
  run_step "export_base_fria" "$repo_root/scripts/export_base_fria.sh"
}

validate_workstation() {
  require_ubuntu_native
  run_step "doctor_bootstrap_ready" "$repo_root/scripts/doctor_bootstrap_ready.sh"
  run_step "doctor_ubuntu_robotics_tools" "$repo_root/scripts/doctor_ubuntu_robotics_tools.sh"
  run_step "doctor_ubuntu_tts" "$repo_root/scripts/doctor_ubuntu_tts.sh"
  run_step "doctor_gazebo_factory_service" "$repo_root/scripts/doctor_gazebo_factory_service.sh" --timeout 20
  run_step "doctor_go2_camera_host" "$repo_root/scripts/doctor_go2_camera_host.sh"
  run_step "doctor_ros_lab_network" "$repo_root/scripts/doctor_ros_lab_network.sh"
  run_step "doctor_ubuntu_nvidia" "$repo_root/scripts/doctor_ubuntu_nvidia.sh"
  run_step "doctor_tailscale_access" "$repo_root/scripts/doctor_tailscale_access.sh"
}

smoke_rosbag_chatter() {
  # shellcheck disable=SC1091
  source "$repo_root/scripts/source_ros_env.sh"
  export ROS_LOCALHOST_ONLY="${ROS_LOCALHOST_ONLY:-1}"

  local log_dir="$repo_root/var/workstation_logs"
  local timestamp
  timestamp="$(date '+%Y%m%d-%H%M%S')"
  local talker_log="$log_dir/${timestamp}-rosbag-talker.log"
  local record_log="$log_dir/${timestamp}-rosbag-record.log"
  local info_log="$log_dir/${timestamp}-rosbag-info.log"
  local play_log="$log_dir/${timestamp}-rosbag-play.log"
  local talker_pid=""

  ros2 run demo_nodes_cpp talker >"$talker_log" 2>&1 &
  talker_pid="$!"

  cleanup_talker() {
    trap - RETURN
    if [[ -n "${talker_pid:-}" ]]; then
      kill "$talker_pid" >/dev/null 2>&1 || true
      wait "$talker_pid" >/dev/null 2>&1 || true
    fi
  }
  trap cleanup_talker RETURN

  sleep 3

  set +e
  timeout --foreground -s INT 8 "$repo_root/scripts/rosbag_record.sh" --label workstation-smoke /chatter >"$record_log" 2>&1
  local rc=$?
  set -e

  case "$rc" in
    0|124|130|143) ;;
    *)
      cat "$record_log" >&2 || true
      return "$rc"
      ;;
  esac

  local bag_path
  bag_path="$(awk -F'Ruta: ' '/Ruta:/ {print $2; exit}' "$record_log")"
  if [[ -z "$bag_path" || ! -d "$bag_path" ]]; then
    echo "No se pudo resolver la bag grabada. Log: $record_log" >&2
    return 1
  fi

  "$repo_root/scripts/rosbag_info.sh" "$bag_path" >"$info_log" 2>&1
  timeout --foreground -s INT 10 "$repo_root/scripts/rosbag_play.sh" "$bag_path" >"$play_log" 2>&1 || true
  printf '[PASS] rosbag smoke: %s\n' "$bag_path"
}

smoke_voice_nav2_bank() (
  local demo_started="false"

  cleanup_voice_demo() {
    if [[ "${demo_started:-false}" == "true" ]]; then
      "$repo_root/scripts/stop_voice_nav2_demo.sh" >/dev/null 2>&1 || true
    fi
  }
  trap cleanup_voice_demo EXIT

  "$repo_root/scripts/run_voice_nav2_demo.sh" --backend mock --headless --no-browser
  demo_started="true"
  "$repo_root/scripts/smoke_tfg_semantic_world.sh"
  "$repo_root/scripts/smoke_voice_nav2_motion.sh"
  "$repo_root/scripts/smoke_voice_nav2_contract.sh"
  "$repo_root/scripts/smoke_voice_nav2_action_catalog.sh"
  "$repo_root/scripts/smoke_tts_gateway.sh"
  "$repo_root/scripts/smoke_voice_nav2_stress.sh"
  "$repo_root/scripts/stop_voice_nav2_demo.sh"
  demo_started="false"
  printf '[PASS] Banco integrado voz + Gazebo/Nav2 + mocks visuales.\n'
)

smoke_workstation() {
  require_ubuntu_native
  run_step "validate_hri_offline_release" "$repo_root/scripts/validate_hri_offline_release.sh"
  run_step "smoke_rosbag_chatter" smoke_rosbag_chatter
  run_step "smoke_aruco_basic" "$repo_root/scripts/smoke_aruco_basic.sh" --show-marker
  run_step "smoke_moveit_basic_headless" "$repo_root/scripts/smoke_moveit_basic.sh" --timeout "$smoke_timeout"
  run_step "smoke_nav2_headless" "$repo_root/scripts/smoke_nav2_sim.sh" --headless --timeout "$smoke_timeout"
  run_step "smoke_nav2_slam_headless" "$repo_root/scripts/smoke_nav2_sim.sh" --headless --slam --timeout "$smoke_timeout"
  run_step "smoke_voice_nav2_bank" smoke_voice_nav2_bank

  if [[ "$gui_local" == "true" ]]; then
    if [[ -z "${DISPLAY:-}" && -z "${WAYLAND_DISPLAY:-}" ]]; then
      warn "Se pidio --gui-local, pero no hay DISPLAY/WAYLAND_DISPLAY."
    else
      run_step "smoke_ubuntu_gui_local" "$repo_root/scripts/smoke_ubuntu_gui_local.sh" --timeout 8
      run_step "smoke_nav2_gui" "$repo_root/scripts/smoke_nav2_sim.sh" --gui --timeout "$smoke_timeout"
    fi
  elif [[ "$headless" == "false" ]]; then
    warn "Sesion grafica detectada, pero no se ejecuta GUI sin --gui-local."
  fi
}

phase "TFG Ubuntu Workstation"
printf 'Repo: %s\n' "$repo_root"
printf 'Comando: %s\n' "$command_name"
printf 'Headless: %s\n' "$headless"
printf 'GUI local: %s\n' "$gui_local"
printf 'Smoke timeout: %ss\n' "$smoke_timeout"
printf 'NVIDIA mode: %s\n' "$nvidia_mode"

case "$command_name" in
  setup)
    setup_workstation
    ;;
  validate)
    validate_workstation
    ;;
  smoke)
    smoke_workstation
    ;;
  all)
    setup_workstation
    validate_workstation
    smoke_workstation
    ;;
esac

write_summary_files "$repo_root/var/host_audit/latest" "tfg_ubuntu_workstation_summary"
overall="$(bootstrap_overall_status)"
case "$overall" in
  PASS) pass "tfg_ubuntu_workstation -> PASS" ;;
  WARN) warn "tfg_ubuntu_workstation -> WARN" ;;
  FAIL) fail "tfg_ubuntu_workstation -> FAIL" ;;
esac

bootstrap_exit_code
exit $?
