#!/usr/bin/env bash
# Launch read-only visualizers used by the OBS TFG production collection.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
runtime_root="$repo_root/var/video_production/visualizers"
log_root="$runtime_root/logs"
dashboard_url="http://127.0.0.1:8765"
dashboard_unit="tfg-video-dashboard.service"

mkdir -p "$log_root"

usage() {
    cat <<'EOF'
Uso: ./scripts/video_visualizers.sh start|preview|stop|status

start   Levanta telemetria/camaras ROS de solo lectura para las fuentes OBS.
preview Ademas abre un RViz de seguridad y el estudio YOLO para inspeccion.
stop    Cierra exclusivamente los procesos y ventanas creados por este script.
status  Muestra disponibilidad y PID de cada componente.
EOF
}

pid_file() {
    printf '%s/%s.pid\n' "$runtime_root" "$1"
}

component_running() {
    local name="$1"
    local file
    file="$(pid_file "$name")"
    [[ -s "$file" ]] || return 1
    local pid
    pid="$(<"$file")"
    [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null
}

dashboard_running() {
    systemctl --user is-active --quiet "$dashboard_unit"
}

start_dashboard() {
    if dashboard_running; then
        echo "[ready] dashboard ya estaba activo como $dashboard_unit."
        return
    fi
    # Retire a legacy setsid instance from versions prior to the persistent
    # systemd unit. This PID belongs exclusively to this script.
    stop_component dashboard
    systemctl --user import-environment \
        DISPLAY XAUTHORITY DBUS_SESSION_BUS_ADDRESS XDG_RUNTIME_DIR \
        >/dev/null 2>&1 || true
    systemctl --user reset-failed "$dashboard_unit" >/dev/null 2>&1 || true
    systemd-run --user \
        --unit="$dashboard_unit" \
        --collect \
        --description="TFG video ROS telemetry dashboard" \
        /bin/bash -lc \
        "cd '$repo_root'; source '$repo_root/scripts/source_ros_env.sh' >/dev/null 2>&1; source '$repo_root/scripts/source_active_simulation_env.sh' >/dev/null 2>&1; exec /usr/bin/python3 '$repo_root/tools/video_metrics_dashboard.py' --host 127.0.0.1 --port 8765" \
        >"$log_root/dashboard-systemd-run.log"
    systemctl --user show "$dashboard_unit" -p MainPID --value \
        >"$(pid_file dashboard)"
    echo "[pass] dashboard persistente activo."
}

stop_dashboard() {
    if dashboard_running; then
        systemctl --user stop "$dashboard_unit"
    fi
    stop_component dashboard
}

start_component() {
    local name="$1"
    shift
    if component_running "$name"; then
        echo "[ready] $name ya estaba activo (PID $(<"$(pid_file "$name")"))."
        return
    fi
    rm -f "$(pid_file "$name")"
    setsid bash -lc "$*" >"$log_root/$name.log" 2>&1 &
    local pid=$!
    printf '%s\n' "$pid" >"$(pid_file "$name")"
    sleep 0.4
    if ! kill -0 "$pid" 2>/dev/null; then
        echo "[error] $name no pudo arrancar; revisa $log_root/$name.log" >&2
        return 1
    fi
    echo "[pass] $name activo (PID $pid)."
}

stop_component() {
    local name="$1"
    local file
    file="$(pid_file "$name")"
    [[ -s "$file" ]] || return 0
    local pid
    pid="$(<"$file")"
    if [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null; then
        kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null || true
        for _ in $(seq 1 20); do
            kill -0 "$pid" 2>/dev/null || break
            sleep 0.15
        done
        if kill -0 "$pid" 2>/dev/null; then
            kill -KILL -- "-$pid" 2>/dev/null || kill -KILL "$pid" 2>/dev/null || true
        fi
    fi
    rm -f "$file"
    echo "[pass] $name detenido."
}

window_id_by_title() {
    local title="$1"
    wmctrl -lx 2>/dev/null |
        awk -v needle="$title" 'index(tolower($0), tolower(needle)) {print $1; exit}'
}

move_window() {
    local title="$1"
    local geometry="$2"
    local id=""
    for _ in $(seq 1 50); do
        id="$(window_id_by_title "$title")"
        [[ -n "$id" ]] && break
        sleep 0.2
    done
    if [[ -n "$id" ]]; then
        wmctrl -ir "$id" -b remove,maximized_vert,maximized_horz 2>/dev/null || true
        wmctrl -ir "$id" -e "0,$geometry" 2>/dev/null || true
    fi
}

close_window() {
    local title="$1"
    local id
    while id="$(window_id_by_title "$title")" && [[ -n "$id" ]]; do
        wmctrl -ic "$id" 2>/dev/null || break
        sleep 0.2
    done
}

start_core() {
    local ros_setup
    ros_setup="$repo_root/scripts/source_ros_env.sh"
    local simulation_setup
    simulation_setup="$repo_root/scripts/source_active_simulation_env.sh"

    start_dashboard

    for _ in $(seq 1 40); do
        curl -fsS "$dashboard_url/health" >/dev/null 2>&1 && break
        sleep 0.2
    done
    if ! curl -fsS "$dashboard_url/health" >/dev/null 2>&1; then
        echo "[error] El dashboard no responde en $dashboard_url." >&2
        return 1
    fi

    echo "[ready] Fuentes de produccion disponibles para OBS."
    echo "         YOLO/metricas: $dashboard_url/studio/yolo"
    echo "         Metricas:      $dashboard_url/dashboard"
    echo "         Camara frontal:$dashboard_url/view/front"
}

start_preview() {
    start_core
    local ros_setup
    ros_setup="$repo_root/scripts/source_ros_env.sh"
    local simulation_setup
    simulation_setup="$repo_root/scripts/source_active_simulation_env.sh"

    start_component safety_rviz \
        "cd '$repo_root'; source '$ros_setup' >/dev/null 2>&1; source '$simulation_setup' >/dev/null 2>&1; exec ros2 run rviz2 rviz2 -d '$repo_root/config/rviz/video_safety.rviz' --ros-args -r __node:=tfg_video_safety_rviz"

    # Chrome puede reutilizar su proceso principal; la ventana se identifica y
    # cierra por su titulo exclusivo, sin terminar otras sesiones del navegador.
    local studio_id
    studio_id="$(window_id_by_title "TFG YOLO Studio")"
    if [[ -z "$studio_id" ]]; then
        google-chrome \
            --new-window \
            --app="$dashboard_url/studio/yolo" \
            --window-position=4480,0 \
            --window-size=1920,1080 \
            >/dev/null 2>&1 &
    fi

    move_window "TFG YOLO Studio" "4480,0,1920,1080"
    move_window "video_safety.rviz" "6400,0,1920,1080"
    echo "[ready] Previsualizadores auxiliares abiertos."
}

stop_all() {
    close_window "TFG YOLO Studio"
    stop_component safety_rviz
    stop_dashboard
}

status_all() {
    local name
    if dashboard_running; then
        echo "[active] dashboard systemd PID $(systemctl --user show "$dashboard_unit" -p MainPID --value)"
    else
        echo "[down]   dashboard"
    fi
    local name="safety_rviz"
    if component_running "$name"; then
        echo "[active] $name PID $(<"$(pid_file "$name")")"
    else
        echo "[down]   $name"
    fi
    if curl -fsS "$dashboard_url/health" >/dev/null 2>&1; then
        echo "[active] dashboard HTTP $dashboard_url"
    else
        echo "[down]   dashboard HTTP $dashboard_url"
    fi
    local studio_id
    studio_id="$(window_id_by_title "TFG YOLO Studio")"
    if [[ -n "$studio_id" ]]; then
        echo "[active] estudio YOLO ventana $studio_id"
    else
        echo "[down]   estudio YOLO"
    fi
}

case "${1:-}" in
    start) start_core ;;
    preview) start_preview ;;
    stop) stop_all ;;
    status) status_all ;;
    -h|--help|"") usage ;;
    *)
        usage >&2
        exit 2
        ;;
esac
