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

is_wsl="false"
if grep -qiE "(microsoft|wsl)" /proc/version 2>/dev/null; then
  is_wsl="true"
fi

for ros_setup in /opt/ros/humble/setup.bash /opt/ros/jazzy/setup.bash; do
  if [[ -f "$ros_setup" ]]; then
    set +u
    # shellcheck disable=SC1090
    . "$ros_setup"
    set -u
    break
  fi
done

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

if [[ "$is_wsl" == "true" ]]; then
  append_check "PASS" "wsl_detected" "WSL2 detectado."
else
  append_check "FAIL" "wsl_detected" "No se ha detectado WSL."
fi

if [[ -d /mnt/wslg ]]; then
  append_check "PASS" "wslg_mount" "/mnt/wslg disponible."
else
  append_check "WARN" "wslg_mount" "/mnt/wslg no existe."
fi

for env_name in WAYLAND_DISPLAY DISPLAY XDG_RUNTIME_DIR PULSE_SERVER; do
  env_value="${!env_name:-}"
  if [[ -n "$env_value" ]]; then
    append_check "PASS" "env:${env_name}" "$env_value"
  else
    append_check "WARN" "env:${env_name}" "Variable vacia."
  fi
done

if command -v nvidia-smi >/dev/null 2>&1; then
  gpu_name="$(nvidia-smi --query-gpu=name --format=csv,noheader 2>/dev/null | head -n1 | sed 's/^[[:space:]]*//;s/[[:space:]]*$//')"
  if [[ -n "$gpu_name" ]]; then
    append_check "PASS" "nvidia_gpu" "$gpu_name"
  else
    append_check "WARN" "nvidia_gpu" "nvidia-smi esta disponible pero no ha devuelto GPU."
  fi
else
  gpu_name=""
  append_check "WARN" "nvidia_gpu" "nvidia-smi no esta disponible en WSL."
fi

if [[ -n "${MESA_D3D12_DEFAULT_ADAPTER_NAME:-}" ]]; then
  append_check "PASS" "env:MESA_D3D12_DEFAULT_ADAPTER_NAME" "$MESA_D3D12_DEFAULT_ADAPTER_NAME"
else
  append_check "WARN" "env:MESA_D3D12_DEFAULT_ADAPTER_NAME" "No definido."
fi

for cmd in glxinfo rviz2 gz gazebo; do
  if command -v "$cmd" >/dev/null 2>&1; then
    append_check "PASS" "command:${cmd}" "$(command -v "$cmd")"
  else
    append_check "WARN" "command:${cmd}" "No instalado."
  fi
done

if command -v glxinfo >/dev/null 2>&1; then
  if glx_output="$(glxinfo -B 2>/dev/null)"; then
    renderer="$(printf '%s\n' "$glx_output" | awk -F': ' '/OpenGL renderer string/{print $2; exit}')"
    append_check "PASS" "opengl_renderer" "${renderer:-renderer desconocido}"
  else
    append_check "WARN" "opengl_renderer" "glxinfo -B no ha devuelto informacion util."
  fi
fi

if command -v glxinfo >/dev/null 2>&1 && [[ -n "${gpu_name:-}" ]]; then
  if forced_glx_output="$(MESA_D3D12_DEFAULT_ADAPTER_NAME="$gpu_name" glxinfo -B 2>/dev/null)"; then
    forced_renderer="$(printf '%s\n' "$forced_glx_output" | awk -F': ' '/OpenGL renderer string/{print $2; exit}')"
    append_check "PASS" "opengl_renderer_with_nvidia_hint" "${forced_renderer:-renderer desconocido}"
  fi
fi

if command -v systemctl >/dev/null 2>&1; then
  systemd_state="$(systemctl is-system-running 2>/dev/null || true)"
  if [[ -n "$systemd_state" ]]; then
    append_check "PASS" "systemd_state" "$systemd_state"
  else
    append_check "WARN" "systemd_state" "Sin respuesta de systemctl."
  fi
fi

summary_json="$output_dir/wsl_graphics_summary.json"
summary_txt="$output_dir/wsl_graphics_summary.txt"

python3 - <<'PY' "$checks_file" "$summary_json" "$summary_txt" "$status" "${PRETTY_NAME:-desconocido}" "$is_wsl"
import json
import pathlib
import platform
import sys

checks = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
report = {
    "overall_status": sys.argv[4],
    "profile": "wsl_graphics",
    "host": {
        "os": sys.argv[5],
        "kernel": platform.release(),
        "wsl": sys.argv[6].lower() == "true",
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
