#!/usr/bin/env bash
# Prepare OBS for the TFG recording without restarting the simulation runtime.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
tool="$repo_root/tools/configure_obs_production.py"
log_root="$repo_root/var/video_production/obs"
unit_name="tfg-video-obs.service"
mkdir -p "$log_root"

if systemctl --user is-active --quiet "$unit_name"; then
    systemctl --user stop "$unit_name"
fi

if pgrep -x obs >/dev/null 2>&1; then
    set +e
    /usr/bin/python3 "$tool" record-status >/dev/null 2>&1
    record_rc=$?
    set -e
    if [[ $record_rc -eq 3 ]]; then
        echo "ERROR: OBS esta grabando. Deten la grabacion antes de reconfigurarlo." >&2
        exit 3
    fi
    echo "[info] Cerrando exclusivamente OBS para aplicar el perfil de produccion."
    obs_window="$(wmctrl -lx 2>/dev/null | awk '/obs\\.obs/ {print $1; exit}')"
    if [[ -n "$obs_window" ]]; then
        wmctrl -ic "$obs_window" 2>/dev/null || true
    else
        pkill -TERM -x obs
    fi
    for _ in $(seq 1 50); do
        pgrep -x obs >/dev/null 2>&1 || break
        sleep 0.2
    done
    if pgrep -x obs >/dev/null 2>&1; then
        echo "ERROR: OBS no cerro limpiamente; no se forzo SIGKILL." >&2
        exit 1
    fi
fi

/usr/bin/python3 "$tool" bootstrap

echo "[info] Iniciando OBS con TFG_Production y Plan_Maestro_TFG."
systemctl --user import-environment \
    DISPLAY XAUTHORITY DBUS_SESSION_BUS_ADDRESS XDG_RUNTIME_DIR >/dev/null 2>&1 || true
systemctl --user reset-failed "$unit_name" >/dev/null 2>&1 || true
for _ in $(seq 1 20); do
    if ! systemctl --user show "$unit_name" >/dev/null 2>&1; then
        break
    fi
    sleep 0.1
done
systemd-run --user \
    --unit="$unit_name" \
    --collect \
    --description="OBS TFG production recorder" \
    /usr/bin/obs \
    --profile TFG_Production \
    --collection Plan_Maestro_TFG \
    --disable-shutdown-check \
    --websocket_ipv4_only \
    >"$log_root/systemd-run.log"

for _ in $(seq 1 80); do
    if (echo >/dev/tcp/127.0.0.1/4455) >/dev/null 2>&1; then
        break
    fi
    sleep 0.25
done
if ! (echo >/dev/tcp/127.0.0.1/4455) >/dev/null 2>&1; then
    echo "ERROR: OBS no habilito WebSocket en 127.0.0.1:4455." >&2
    exit 1
fi

obs_ready=0
for _ in $(seq 1 60); do
    set +e
    /usr/bin/python3 "$tool" record-status >/dev/null 2>&1
    ready_rc=$?
    set -e
    if [[ $ready_rc -eq 0 ]]; then
        obs_ready=1
        break
    fi
    if [[ $ready_rc -eq 3 ]]; then
        echo "ERROR: OBS inicio una grabacion inesperada." >&2
        exit 3
    fi
    sleep 0.25
done
if [[ $obs_ready -ne 1 ]]; then
    echo "ERROR: OBS abrio el puerto pero no completo su inicializacion." >&2
    exit 1
fi

/usr/bin/python3 "$tool" configure
/usr/bin/python3 "$tool" audit
systemctl --user show "$unit_name" -p MainPID --value >"$log_root/obs.pid"
echo "[ready] OBS preparado. La simulacion existente no se ha reiniciado."
