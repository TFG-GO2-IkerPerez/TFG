#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
source "$repo_root/scripts/lib/systemd_unit_renderer.sh"
source_unit="$repo_root/systemd/tfg-yolo26-runtime-validation.service"
unit_dir="$(tfg_systemd_unit_dir)"
installed_unit="$unit_dir/tfg-yolo26-runtime-validation.service"
unit="tfg-yolo26-runtime-validation.service"
action="${1:-status}"

usage() {
  printf 'Usage: %s {install|start|restart|status|logs|verify|stop|disable}\n' "$0"
}

install_unit() {
  if [[ ! -f "$source_unit" ]]; then
    printf 'ERROR: unit template not found: %s\n' "$source_unit" >&2
    exit 2
  fi
  tfg_install_systemd_unit_template "$source_unit" "$installed_unit" "$repo_root"
  if [[ "$TFG_SYSTEMD_UNIT_CHANGED" == "yes" ]]; then
    sudo systemctl daemon-reload
  fi
}

case "$action" in
  start)
    install_unit
    sudo systemctl reset-failed "$unit" 2>/dev/null || true
    sudo systemctl enable "$unit"
    sudo systemctl start --no-block "$unit"
    printf '[PASS] Persistent YOLO26 runtime validation started: %s\n' "$unit"
    ;;
  restart)
    install_unit
    sudo systemctl reset-failed "$unit" 2>/dev/null || true
    sudo systemctl enable "$unit"
    sudo systemctl restart --no-block "$unit"
    printf '[PASS] Persistent YOLO26 runtime validation restarted: %s\n' "$unit"
    ;;
  status)
    systemctl show "$unit" \
      -p Id -p LoadState -p ActiveState -p SubState -p MainPID \
      -p NRestarts -p Result -p ExecMainStatus -p ControlGroup || true
    ;;
  install)
    install_unit
    printf '[PASS] YOLO26 runtime validation unit materialized without starting it.\n'
    ;;
  logs)
    journalctl -u "$unit" -n "${TFG_YOLO26_VALIDATION_LOG_LINES:-160}" --no-pager
    ;;
  verify)
    tfg_verify_installed_systemd_unit_template \
      "$source_unit" "$installed_unit" "$repo_root"
    if ! systemctl is-enabled "$unit" >/dev/null 2>&1; then
      printf 'ERROR: service is not enabled for boot recovery: %s\n' "$unit" >&2
      exit 2
    fi
    printf '[PASS] YOLO26 runtime validation persistence contract is valid.\n'
    ;;
  stop)
    sudo systemctl stop "$unit"
    printf '[PASS] YOLO26 runtime validation stopped.\n'
    ;;
  disable)
    sudo systemctl disable --now "$unit"
    printf '[PASS] YOLO26 runtime validation service disabled.\n'
    ;;
  -h|--help)
    usage
    ;;
  *)
    printf 'Unknown action: %s\n' "$action" >&2
    usage >&2
    exit 2
    ;;
esac
