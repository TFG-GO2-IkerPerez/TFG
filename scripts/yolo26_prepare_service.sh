#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source_unit="$repo_root/systemd/tfg-yolo26-prepare.service"
installed_unit="/etc/systemd/system/tfg-yolo26-prepare.service"
unit="tfg-yolo26-prepare.service"
action="${1:-status}"

install_unit() {
  if [[ ! -f "$source_unit" ]]; then
    printf 'ERROR: unit template not found: %s\n' "$source_unit" >&2
    exit 2
  fi
  if [[ ! -f "$installed_unit" ]] || ! cmp -s "$source_unit" "$installed_unit"; then
    sudo install -o root -g root -m 0644 "$source_unit" "$installed_unit"
  fi
  sudo systemctl daemon-reload
}

case "$action" in
  start)
    install_unit
    sudo systemctl reset-failed "$unit" 2>/dev/null || true
    sudo systemctl enable "$unit"
    sudo systemctl start --no-block "$unit"
    printf '[PASS] Persistent YOLO26 preparation started: %s\n' "$unit"
    ;;
  status)
    systemctl show "$unit" \
      -p Id -p LoadState -p ActiveState -p SubState -p MainPID \
      -p NRestarts -p Result -p ExecMainStatus -p ControlGroup || true
    ;;
  logs)
    journalctl -u "$unit" -n "${TFG_YOLO26_PREPARE_LOG_LINES:-120}" --no-pager
    ;;
  verify)
    install_unit
    systemd-analyze verify "$installed_unit"
    if ! systemctl is-enabled "$unit" >/dev/null 2>&1; then
      printf 'ERROR: service is not enabled for boot recovery: %s\n' "$unit" >&2
      exit 2
    fi
    printf '[PASS] YOLO26 preparation persistence contract is valid.\n'
    ;;
  stop)
    sudo systemctl stop "$unit"
    printf '[PASS] YOLO26 preparation stopped; pip can resume on next start.\n'
    ;;
  disable)
    sudo systemctl disable --now "$unit"
    printf '[PASS] YOLO26 preparation service disabled.\n'
    ;;
  *)
    printf 'Usage: %s {start|status|logs|verify|stop|disable}\n' "$0" >&2
    exit 2
    ;;
esac
