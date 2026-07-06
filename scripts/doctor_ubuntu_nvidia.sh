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

if [[ -f /etc/os-release ]]; then
  # shellcheck disable=SC1091
  . /etc/os-release
  append_check "PASS" "ubuntu_release" "${PRETTY_NAME:-desconocido}"
else
  append_check "FAIL" "ubuntu_release" "No existe /etc/os-release"
fi

if lspci -nn | grep -qi nvidia; then
  gpu_lines="$(lspci -nn | grep -i nvidia | paste -sd ';' -)"
  append_check "PASS" "nvidia_gpu_detected" "$gpu_lines"
else
  append_check "PASS" "nvidia_gpu_detected" "No hay GPU NVIDIA PCI."
fi

if command -v ubuntu-drivers >/dev/null 2>&1; then
  recommended="$(
    ubuntu-drivers devices 2>/dev/null |
      awk -F: '/driver[[:space:]]*:/ && /recommended/ {gsub(/^[[:space:]]+|[[:space:]]+$/, "", $2); split($2, a, " "); print a[1]; exit}'
  )"
  if [[ -n "$recommended" ]]; then
    append_check "PASS" "nvidia_recommended_driver" "$recommended"
    if dpkg -s "$recommended" >/dev/null 2>&1; then
      append_check "PASS" "nvidia_recommended_installed" "$recommended instalado"
    else
      recommended_branch="$(printf '%s' "$recommended" | sed -nE 's/^nvidia-driver-([0-9]+).*/\1/p')"
      same_branch_installed=""
      if [[ -n "$recommended_branch" ]]; then
        same_branch_installed="$(
          {
            dpkg-query -W -f='${binary:Package}\t${Status}\n' \
              "nvidia-driver-${recommended_branch}" \
              "nvidia-driver-${recommended_branch}-open" 2>/dev/null || true
          } | awk -F '\t' '$2 == "install ok installed" {print $1; exit}'
        )"
      fi
      smi_driver="$(
        {
          nvidia-smi --query-gpu=driver_version --format=csv,noheader 2>/dev/null || true
        } | sed -n '1p' |
          tr -d '[:space:]'
      )"
      if [[ -n "$same_branch_installed" && -n "$recommended_branch" && "$smi_driver" == "$recommended_branch".* ]]; then
        append_check "PASS" "nvidia_recommended_installed" "$same_branch_installed instalado y activo en rama $smi_driver; equivalente operativo a $recommended"
      else
        append_check "WARN" "nvidia_recommended_installed" "$recommended no instalado"
      fi
    fi
  else
    append_check "WARN" "nvidia_recommended_driver" "ubuntu-drivers no propone driver recomendado."
  fi
else
  append_check "WARN" "command:ubuntu-drivers" "ubuntu-drivers-common no instalado."
fi

if grep -qw nomodeset /proc/cmdline; then
  append_check "WARN" "kernel:nomodeset" "nomodeset activo; acelera/deshabilita drivers graficos. No se corrige automaticamente."
else
  append_check "PASS" "kernel:nomodeset" "nomodeset no activo."
fi

if command -v mokutil >/dev/null 2>&1; then
  sb_state="$(mokutil --sb-state 2>/dev/null | sed -n '1p' || true)"
  append_check "PASS" "secure_boot" "${sb_state:-desconocido}"
fi

if command -v nvidia-smi >/dev/null 2>&1; then
  if smi="$(nvidia-smi --query-gpu=name,driver_version --format=csv,noheader 2>/dev/null | sed -n '1p')"; then
    append_check "PASS" "nvidia_smi" "$smi"
  else
    append_check "WARN" "nvidia_smi" "nvidia-smi existe pero no comunica con el driver."
  fi
else
  append_check "WARN" "nvidia_smi" "nvidia-smi no disponible."
fi

if awk '$1 ~ /^nvidia/ {found = 1} END {exit !found}' /proc/modules; then
  append_check "PASS" "module:nvidia" "$(awk '$1 ~ /^nvidia/ {print $1}' /proc/modules | paste -sd ',' -)"
else
  append_check "WARN" "module:nvidia" "Modulo nvidia no cargado."
fi

summary_json="$output_dir/nvidia_summary.json"
summary_txt="$output_dir/nvidia_summary.txt"

python3 - <<'PY' "$checks_file" "$summary_json" "$summary_txt" "$status"
import json
import pathlib
import sys

checks = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
payload = {"overall_status": sys.argv[4], "profile": "ubuntu_nvidia", "checks": checks}
pathlib.Path(sys.argv[2]).write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
pathlib.Path(sys.argv[3]).write_text("\n".join(f"[{c['status']}] {c['name']}: {c['detail']}" for c in checks) + "\n", encoding="utf-8")
print(json.dumps(payload, ensure_ascii=False, indent=2))
PY

case "$status" in
  PASS) exit 0 ;;
  WARN) exit 2 ;;
  *) exit 1 ;;
esac
