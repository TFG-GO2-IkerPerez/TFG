#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
output_dir="$repo_root/var/host_audit/latest"
mkdir -p "$output_dir"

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

if grep -qw nomodeset /proc/cmdline; then
  append_check "FAIL" "kernel:nomodeset" "$(cat /proc/cmdline)"
else
  append_check "PASS" "kernel:nomodeset" "no presente"
fi

if compgen -G "/dev/dri/renderD*" >/dev/null; then
  append_check "PASS" "dri:render_node" "$(ls /dev/dri/renderD* | tr '\n' ' ')"
else
  append_check "FAIL" "dri:render_node" "No hay /dev/dri/renderD*. Revisa KMS/driver grafico."
fi

if command -v lspci >/dev/null 2>&1; then
  gpu_summary="$(lspci -nnk | grep -EA4 'VGA|3D|Display' | tr '\n' ' ')"
  append_check "PASS" "pci:gpu" "${gpu_summary:-sin GPU PCI detectada}"
fi

if groups | grep -qw video; then
  append_check "PASS" "group:video" "$(groups)"
else
  append_check "WARN" "group:video" "$(groups)"
fi

if getent group render >/dev/null 2>&1; then
  if groups | grep -qw render; then
    append_check "PASS" "group:render" "$(groups)"
  else
    append_check "WARN" "group:render" "$(groups)"
  fi
else
  append_check "SKIP" "group:render" "El grupo render no existe en este host."
fi

headless_session="false"
if [[ -n "${SSH_CONNECTION:-}" || -n "${SSH_TTY:-}" ]]; then
  headless_session="true"
fi

if [[ "$headless_session" == "true" ]]; then
  pid="$(pgrep -u "$USER" -n gnome-shell || true)"
  if [[ -n "$pid" ]]; then
    export DISPLAY="$(tr '\0' '\n' </proc/"$pid"/environ | sed -n 's/^DISPLAY=//p' | sed -n '1p')"
    export WAYLAND_DISPLAY="$(tr '\0' '\n' </proc/"$pid"/environ | sed -n 's/^WAYLAND_DISPLAY=//p' | sed -n '1p')"
    export XDG_RUNTIME_DIR="$(tr '\0' '\n' </proc/"$pid"/environ | sed -n 's/^XDG_RUNTIME_DIR=//p' | sed -n '1p')"
    export DBUS_SESSION_BUS_ADDRESS="$(tr '\0' '\n' </proc/"$pid"/environ | sed -n 's/^DBUS_SESSION_BUS_ADDRESS=//p' | sed -n '1p')"
    export XAUTHORITY="$(tr '\0' '\n' </proc/"$pid"/environ | sed -n 's/^XAUTHORITY=//p' | sed -n '1p')"
    unset SSH_CONNECTION SSH_TTY
  fi
fi

if command -v glxinfo >/dev/null 2>&1 && [[ -n "${DISPLAY:-}" || -n "${WAYLAND_DISPLAY:-}" ]]; then
  if glx_output="$(glxinfo -B 2>/dev/null)"; then
    renderer="$(printf '%s\n' "$glx_output" | awk -F': ' '/OpenGL renderer string/{print $2; exit}')"
    accelerated="$(printf '%s\n' "$glx_output" | awk -F': ' '/Accelerated/{print $2; exit}')"
    if [[ "$accelerated" == "yes" && "$renderer" != *llvmpipe* ]]; then
      append_check "PASS" "opengl:renderer" "${renderer:-desconocido}; accelerated=${accelerated:-?}"
    else
      append_check "FAIL" "opengl:renderer" "${renderer:-desconocido}; accelerated=${accelerated:-?}"
    fi
  else
    append_check "WARN" "opengl:renderer" "glxinfo -B no devolvio informacion util."
  fi
else
  append_check "SKIP" "opengl:renderer" "Sin sesion grafica detectable."
fi

summary_json="$output_dir/graphics_accel_summary.json"
summary_txt="$output_dir/graphics_accel_summary.txt"

python3 - <<'PY' "$checks_file" "$summary_json" "$summary_txt" "$status"
import json
import pathlib
import sys

checks = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
report = {"overall_status": sys.argv[4], "profile": "graphics_accel", "checks": checks}
pathlib.Path(sys.argv[2]).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
pathlib.Path(sys.argv[3]).write_text("\n".join(f"[{c['status']}] {c['name']}: {c['detail']}" for c in checks) + "\n", encoding="utf-8")
print(json.dumps(report, ensure_ascii=False, indent=2))
PY

[[ "$status" != "FAIL" ]]
