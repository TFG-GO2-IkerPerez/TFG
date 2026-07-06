#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
output_dir="$repo_root/var/host_audit/latest"
mkdir -p "$output_dir"

if [[ ! -f /etc/os-release ]]; then
  echo "No existe /etc/os-release." >&2
  exit 1
fi

graphics_env="${HOME}/.config/tfg/wsl.graphics.env"
if [[ -f "$graphics_env" ]]; then
  set -a
  # shellcheck disable=SC1090
  source "$graphics_env"
  set +a
fi

# shellcheck disable=SC1091
. /etc/os-release

if [[ -f "$repo_root/scripts/source_ros_env.sh" ]]; then
  # shellcheck disable=SC1090
  . "$repo_root/scripts/source_ros_env.sh"
fi

status="PASS"
checks_file="$(mktemp)"
trap 'rm -f "$checks_file"' EXIT

append_check() {
  local level="$1"
  local name="$2"
  local detail="$3"
  python3 - <<'PY' "$checks_file" "$level" "$name" "$detail"
import json
import pathlib
import sys

path = pathlib.Path(sys.argv[1])
records = json.loads(path.read_text(encoding="utf-8")) if path.exists() and path.stat().st_size else []
records.append({"name": sys.argv[3], "status": sys.argv[2], "detail": sys.argv[4]})
path.write_text(json.dumps(records, ensure_ascii=False), encoding="utf-8")
PY
  if [[ "$level" == "FAIL" ]]; then
    status="FAIL"
  elif [[ "$level" == "WARN" && "$status" != "FAIL" ]]; then
    status="WARN"
  fi
}

append_check "PASS" "ubuntu_release" "${PRETTY_NAME:-desconocido}"

headless_session="false"
if [[ -n "${SSH_CONNECTION:-}" || -n "${SSH_TTY:-}" ]]; then
  headless_session="true"
elif [[ -z "${DISPLAY:-}" && -z "${WAYLAND_DISPLAY:-}" ]]; then
  headless_session="true"
fi

if [[ "$headless_session" == "true" ]]; then
  append_check "SKIP" "graphics_session" "Sesion SSH o headless; la GUI oficial se valida localmente en Ubuntu."
else
  append_check "PASS" "graphics_session" "Sesion grafica local detectada."
fi

for env_name in WAYLAND_DISPLAY DISPLAY XDG_RUNTIME_DIR PULSE_SERVER; do
  env_value="${!env_name:-}"
  if [[ -n "$env_value" ]]; then
    append_check "PASS" "env:${env_name}" "$env_value"
  elif [[ "$headless_session" == "true" && "$env_name" != "XDG_RUNTIME_DIR" ]]; then
    append_check "SKIP" "env:${env_name}" "Variable no requerida en sesion SSH/headless."
  elif [[ "$env_name" == "WAYLAND_DISPLAY" && -n "${DISPLAY:-}" ]]; then
    append_check "SKIP" "env:${env_name}" "Sesion X11 activa via DISPLAY=${DISPLAY}; Wayland no requerido."
  elif [[ "$env_name" == "PULSE_SERVER" && -S "${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/pulse/native" ]]; then
    append_check "PASS" "env:${env_name}" "Socket PulseAudio/PipeWire por defecto disponible."
  else
    append_check "WARN" "env:${env_name}" "Variable vacia."
  fi
done

for cmd in glxinfo ros2 rviz2 gz gazebo; do
  if command -v "$cmd" >/dev/null 2>&1; then
    append_check "PASS" "command:${cmd}" "$(command -v "$cmd")"
  else
    append_check "WARN" "command:${cmd}" "No instalado."
  fi
done

if command -v ros2 >/dev/null 2>&1; then
  if ros2 bag --help >/dev/null 2>&1; then
    append_check "PASS" "command:ros2_bag" "ros2 bag disponible"
  else
    append_check "WARN" "command:ros2_bag" "ros2 bag no responde correctamente."
  fi
fi

if command -v glxinfo >/dev/null 2>&1; then
  if [[ "$headless_session" == "true" ]]; then
    append_check "SKIP" "opengl_renderer" "Sesion SSH/headless; renderer OpenGL se valida localmente."
  elif glx_output="$(glxinfo -B 2>/dev/null)"; then
    renderer="$(printf '%s\n' "$glx_output" | awk -F': ' '/OpenGL renderer string/{print $2; exit}')"
    append_check "PASS" "opengl_renderer" "${renderer:-renderer desconocido}"
  else
    append_check "WARN" "opengl_renderer" "glxinfo -B no ha devuelto informacion util."
  fi
fi

summary_json="$output_dir/ros_graphics_summary.json"
summary_txt="$output_dir/ros_graphics_summary.txt"

python3 - <<'PY' "$checks_file" "$summary_json" "$summary_txt" "$status" "${PRETTY_NAME:-desconocido}"
import json
import pathlib
import platform
import sys

checks = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
report = {
    "overall_status": sys.argv[4],
    "profile": "ros_graphics",
    "host": {
        "os": sys.argv[5],
        "kernel": platform.release(),
    },
    "checks": checks,
}
pathlib.Path(sys.argv[2]).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
lines = [f"[{item['status']}] {item['name']}: {item['detail']}" for item in checks]
pathlib.Path(sys.argv[3]).write_text("\n".join(lines) + "\n", encoding="utf-8")
print(json.dumps(report, ensure_ascii=False, indent=2))
PY

if [[ "$status" == "FAIL" ]]; then
  exit 1
fi
