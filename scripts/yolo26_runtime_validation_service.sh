#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source_unit="$repo_root/systemd/tfg-yolo26-runtime-validation.service"
installed_unit="/etc/systemd/system/tfg-yolo26-runtime-validation.service"
unit="tfg-yolo26-runtime-validation.service"
action="${1:-status}"

usage() {
  printf 'Usage: %s {start|restart|status|logs|verify|stop|disable}\n' "$0"
}

install_unit() {
  if [[ ! -f "$source_unit" ]]; then
    printf 'ERROR: unit template not found: %s\n' "$source_unit" >&2
    exit 2
  fi
  if [[ ! -f "$installed_unit" ]] || ! cmp -s "$source_unit" "$installed_unit"; then
    sudo install -o root -g root -m 0644 "$source_unit" "$installed_unit"
  fi
  install -d -m 0755 "$HOME/.local/bin"
  ln -sfn \
    "$repo_root/tools/run_yolo26_runtime_validation.py" \
    "$HOME/.local/bin/tfg-yolo26-runtime-validation-controller"
  sudo systemctl daemon-reload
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
  logs)
    journalctl -u "$unit" -n "${TFG_YOLO26_VALIDATION_LOG_LINES:-160}" --no-pager
    ;;
  verify)
    install_unit
    systemd-analyze verify "$installed_unit"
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
