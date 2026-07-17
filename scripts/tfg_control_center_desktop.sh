#!/usr/bin/env bash
set -euo pipefail

launcher_repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
requested_repo_root="${1:-${TFG_DESKTOP_REPO_ROOT:-$launcher_repo_root}}"

usage() {
  cat <<'EOF'
Uso: tfg_control_center_desktop.sh RUTA_REPO

Wrapper para el icono GNOME del Centro de Control. Recupera un entorno grafico
del usuario actual cuando el lanzador Desktop no lo ha heredado y abre el
entrypoint canonico scripts/tfg_control_center.sh en una terminal visible.
EOF
}

if [[ "$requested_repo_root" == "-h" || "$requested_repo_root" == "--help" ]]; then
  usage
  exit 0
fi

if ! repo_root="$(cd "$requested_repo_root" 2>/dev/null && pwd -P)"; then
  echo "[FAIL] El checkout instalado ya no existe: $requested_repo_root" >&2
  echo "Reinstala el icono desde el checkout actual con ./scripts/install_v2_visualizacion_desktop.sh." >&2
  exit 1
fi
if [[ "$repo_root" != "$launcher_repo_root" ]]; then
  echo "[FAIL] El icono apunta a un checkout distinto del lanzador canonico." >&2
  echo "Esperado: $launcher_repo_root" >&2
  echo "Recibido: $repo_root" >&2
  echo "Reinstala los iconos desde el checkout actual con ./scripts/install_v2_visualizacion_desktop.sh." >&2
  exit 1
fi
if [[ ! -x "$repo_root/scripts/tfg_control_center.sh" ]]; then
  echo "[FAIL] No se encuentra el entrypoint canonico: $repo_root/scripts/tfg_control_center.sh" >&2
  exit 1
fi

desktop_uid="$(id -u)"

runtime_dir_is_safe() {
  local candidate="$1"
  [[ "$candidate" == "/run/user/$desktop_uid" ]] || return 1
  [[ -d "$candidate" ]] || return 1
  [[ "$(stat -c '%u' "$candidate" 2>/dev/null || true)" == "$desktop_uid" ]]
}

wayland_display_is_safe() {
  local runtime_dir="$1"
  local display_name="$2"
  [[ "$display_name" =~ ^wayland-[A-Za-z0-9._-]+$ ]] || return 1
  [[ -S "$runtime_dir/$display_name" ]] || return 1
  [[ "$(stat -c '%u' "$runtime_dir/$display_name" 2>/dev/null || true)" == "$desktop_uid" ]]
}

display_is_safe() {
  [[ "$1" =~ ^:[0-9]+(\.[0-9]+)?$ ]]
}

discover_gnome_session_environment() {
  local candidate_runtime=""
  local candidate_display=""
  local candidate_wayland=""
  local candidate_dbus=""
  local pid comm entry

  while read -r pid comm; do
    case "$comm" in
      gnome-shell|gnome-session-binary|gnome-session)
        ;;
      *)
        continue
        ;;
    esac
    [[ -r "/proc/$pid/environ" ]] || continue
    while IFS= read -r entry; do
      case "$entry" in
        XDG_RUNTIME_DIR=/run/user/"$desktop_uid")
          candidate_runtime="${entry#XDG_RUNTIME_DIR=}"
          ;;
        DISPLAY=:*)
          candidate_display="${entry#DISPLAY=}"
          ;;
        WAYLAND_DISPLAY=wayland-*)
          candidate_wayland="${entry#WAYLAND_DISPLAY=}"
          ;;
        DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/"$desktop_uid"/bus*)
          candidate_dbus="${entry#DBUS_SESSION_BUS_ADDRESS=}"
          ;;
      esac
    done < <(tr '\0' '\n' <"/proc/$pid/environ")
  done < <(ps -u "$desktop_uid" -o pid= -o comm= 2>/dev/null)

  if [[ -z "${XDG_RUNTIME_DIR:-}" ]] && runtime_dir_is_safe "$candidate_runtime"; then
    export XDG_RUNTIME_DIR="$candidate_runtime"
  fi
  if [[ -z "${DISPLAY:-}" ]] && display_is_safe "$candidate_display"; then
    export DISPLAY="$candidate_display"
  fi
  if [[ -n "${XDG_RUNTIME_DIR:-}" && -z "${WAYLAND_DISPLAY:-}" ]] && \
    wayland_display_is_safe "$XDG_RUNTIME_DIR" "$candidate_wayland"; then
    export WAYLAND_DISPLAY="$candidate_wayland"
  fi
  if [[ -z "${DBUS_SESSION_BUS_ADDRESS:-}" && -n "$candidate_dbus" ]]; then
    export DBUS_SESSION_BUS_ADDRESS="$candidate_dbus"
  fi
}

prepare_graphical_environment() {
  if ! runtime_dir_is_safe "${XDG_RUNTIME_DIR:-}"; then
    unset XDG_RUNTIME_DIR WAYLAND_DISPLAY DBUS_SESSION_BUS_ADDRESS
  fi
  if [[ -n "${DISPLAY:-}" ]] && ! display_is_safe "$DISPLAY"; then
    unset DISPLAY
  fi
  discover_gnome_session_environment

  if [[ -z "${XDG_RUNTIME_DIR:-}" ]] && runtime_dir_is_safe "/run/user/$desktop_uid"; then
    export XDG_RUNTIME_DIR="/run/user/$desktop_uid"
  fi
  if [[ -n "${XDG_RUNTIME_DIR:-}" && -n "${WAYLAND_DISPLAY:-}" ]] && \
    ! wayland_display_is_safe "$XDG_RUNTIME_DIR" "$WAYLAND_DISPLAY"; then
    unset WAYLAND_DISPLAY
  fi
  if [[ -n "${XDG_RUNTIME_DIR:-}" && -z "${WAYLAND_DISPLAY:-}" ]]; then
    local socket
    for socket in "$XDG_RUNTIME_DIR"/wayland-*; do
      [[ -S "$socket" ]] || continue
      if wayland_display_is_safe "$XDG_RUNTIME_DIR" "${socket##*/}"; then
        export WAYLAND_DISPLAY="${socket##*/}"
        break
      fi
    done
  fi

  if [[ -n "${DISPLAY:-}" || -n "${WAYLAND_DISPLAY:-}" ]]; then
    printf '[TFG] Sesion grafica preparada: DISPLAY=%s WAYLAND_DISPLAY=%s XDG_RUNTIME_DIR=%s\n' \
      "${DISPLAY:-<unset>}" "${WAYLAND_DISPLAY:-<unset>}" "${XDG_RUNTIME_DIR:-<unset>}"
  else
    echo "[WARN] No se encontro una sesion grafica GNOME segura; la API local arrancara, pero no podra abrir ventanas nativas." >&2
  fi
}

run_in_terminal() {
  # Desktop launchers inherit the graphical session wholesale. Start the
  # terminal command with a minimal environment; tfg_control_center.sh loads
  # its own local configuration after this boundary.
  local safe_path="${PATH:-/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin}"
  local -a gui_env=(
    env -i
    "HOME=$HOME"
    "USER=${USER:-$(id -un)}"
    "LOGNAME=${LOGNAME:-${USER:-$(id -un)}}"
    "SHELL=${SHELL:-/bin/bash}"
    "PATH=$safe_path"
    "TFG_DESKTOP_REPO_ROOT=$repo_root"
    "TFG_CONTROL_CENTER_HOST=127.0.0.1"
    "TFG_CONTROL_CENTER_PORT=8010"
    "TFG_TARGET_MODE=SIMULATION"
  )
  local variable value
  for variable in DISPLAY WAYLAND_DISPLAY XDG_RUNTIME_DIR DBUS_SESSION_BUS_ADDRESS; do
    value="${!variable:-}"
    [[ -n "$value" ]] && gui_env+=("$variable=$value")
  done

  # shellcheck disable=SC2016 # The inner shell must expand these variables.
  local -a command=(
    bash -c '
      repo_root="$1"
      cd "$repo_root" || exit 1
      # V2 00 is the daily simulation entrypoint. The canonical launcher
      # prepares the semantic rules/local/Gemini cascade before starting the
      # Control Center, then the simulation endpoint forces SIMULATION mode.
      ./scripts/tfg_control_center.sh --host 127.0.0.1 --port 8010 --start-simulation
      status=$?
      echo
      if [[ "$status" -ne 0 ]]; then
        echo "[FAIL] El Centro de Control termino con codigo $status."
        echo "Revisa var/control_center/launcher/control_center_latest.log"
      else
        echo "[INFO] El Centro de Control ha terminado correctamente."
      fi
      echo
      read -rp "Pulsa Enter para cerrar esta terminal..." _
      exit "$status"
    ' tfg-control-center-desktop "$repo_root"
  )

  if [[ -n "${TERMINAL:-}" ]]; then
    exec "$TERMINAL" -e "${gui_env[@]}" "${command[@]}"
  fi
  if command -v gnome-terminal >/dev/null 2>&1; then
    exec gnome-terminal --wait -- "${gui_env[@]}" "${command[@]}"
  fi
  if command -v x-terminal-emulator >/dev/null 2>&1; then
    exec x-terminal-emulator -e "${gui_env[@]}" "${command[@]}"
  fi
  exec "${gui_env[@]}" "${command[@]}"
}

prepare_graphical_environment
run_in_terminal
