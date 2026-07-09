#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
output_dir="$repo_root/var/host_audit/latest"
mkdir -p "$output_dir"

expected_gpu_regex="${TFG_EXPECTED_GPU_REGEX:-RTX 4060|GeForce RTX 4060|NVIDIA.*4060}"
min_vram_mib="${TFG_MIN_GPU_MEMORY_MIB:-7000}"
min_root_total_gib="${TFG_MIN_ROOT_TOTAL_GIB:-140}"
min_root_free_gib="${TFG_MIN_ROOT_FREE_GIB:-45}"
max_docker_build_cache_gib="${TFG_MAX_DOCKER_BUILD_CACHE_GIB:-40}"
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
records.append({"status": sys.argv[2], "name": sys.argv[3], "detail": sys.argv[4]})
path.write_text(json.dumps(records, ensure_ascii=False), encoding="utf-8")
PY
  if [[ "$level" == "FAIL" ]]; then
    status="FAIL"
  elif [[ "$level" == "WARN" && "$status" != "FAIL" ]]; then
    status="WARN"
  fi
}

version_id="unknown"
pretty_name="unknown"
if [[ -f /etc/os-release ]]; then
  # shellcheck disable=SC1091
  . /etc/os-release
  version_id="${VERSION_ID:-unknown}"
  pretty_name="${PRETTY_NAME:-unknown}"
fi

if [[ "${ID:-}" == "ubuntu" && "$version_id" == "22.04" ]]; then
  append_check "PASS" "ubuntu_22_04" "$pretty_name"
else
  append_check "FAIL" "ubuntu_22_04" "Se esperaba Ubuntu 22.04 nativo; detectado: $pretty_name"
fi

if grep -qiE "(microsoft|wsl)" /proc/version 2>/dev/null; then
  append_check "FAIL" "native_host" "WSL detectado; este perfil exige Ubuntu nativo."
else
  append_check "PASS" "native_host" "Ubuntu nativo detectado."
fi

if df -Pm / >/dev/null 2>&1; then
  read -r root_total_mib root_free_mib < <(df -Pm / | awk 'NR==2 {print $2, $4}')
  min_root_total_mib=$((min_root_total_gib * 1024))
  min_root_free_mib=$((min_root_free_gib * 1024))
  if [[ "$root_total_mib" =~ ^[0-9]+$ && "$root_total_mib" -ge "$min_root_total_mib" ]]; then
    append_check "PASS" "root_disk_total" "root=${root_total_mib}MiB >= ${min_root_total_mib}MiB (${min_root_total_gib}GiB recomendado)"
  else
    append_check "FAIL" "root_disk_total" "root=${root_total_mib:-desconocido}MiB < ${min_root_total_mib}MiB; reservar al menos ${min_root_total_gib}GiB"
  fi
  if [[ "$root_free_mib" =~ ^[0-9]+$ && "$root_free_mib" -ge "$min_root_free_mib" ]]; then
    append_check "PASS" "root_disk_free" "free=${root_free_mib}MiB >= ${min_root_free_gib}GiB"
  else
    append_check "WARN" "root_disk_free" "free=${root_free_mib:-desconocido}MiB < ${min_root_free_gib}GiB; limpiar cache Docker/rosbags/datasets antes de gates largos"
  fi
else
  append_check "WARN" "root_disk" "No se pudo consultar df -Pm /."
fi

if grep -qw nomodeset /proc/cmdline; then
  append_check "FAIL" "kernel_nomodeset" "nomodeset activo; bloqueara aceleracion grafica real."
else
  append_check "PASS" "kernel_nomodeset" "nomodeset no activo."
fi

if command -v lspci >/dev/null 2>&1; then
  gpu_pci="$(lspci -nn | grep -i nvidia | paste -sd ';' - || true)"
  if [[ -n "$gpu_pci" ]]; then
    append_check "PASS" "nvidia_pci" "$gpu_pci"
  else
    append_check "FAIL" "nvidia_pci" "No se detecta GPU NVIDIA PCI."
  fi
else
  append_check "WARN" "command_lspci" "pciutils/lspci no disponible."
fi

if command -v nvidia-smi >/dev/null 2>&1; then
  smi_line="$(nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv,noheader,nounits 2>/dev/null | sed -n '1p' || true)"
  if [[ -z "$smi_line" ]]; then
    append_check "FAIL" "nvidia_smi" "nvidia-smi existe pero no comunica con el driver."
  else
    gpu_name="$(printf '%s' "$smi_line" | awk -F, '{gsub(/^[[:space:]]+|[[:space:]]+$/, "", $1); print $1}')"
    driver_version="$(printf '%s' "$smi_line" | awk -F, '{gsub(/^[[:space:]]+|[[:space:]]+$/, "", $2); print $2}')"
    vram_mib="$(printf '%s' "$smi_line" | awk -F, '{gsub(/^[[:space:]]+|[[:space:]]+$/, "", $3); print $3}')"
    append_check "PASS" "nvidia_smi" "$gpu_name driver=$driver_version vram=${vram_mib}MiB"
    if [[ "$gpu_name" =~ $expected_gpu_regex ]]; then
      append_check "PASS" "expected_gpu" "$gpu_name coincide con $expected_gpu_regex"
    else
      append_check "WARN" "expected_gpu" "$gpu_name no coincide con $expected_gpu_regex"
    fi
    if [[ "$vram_mib" =~ ^[0-9]+$ && "$vram_mib" -ge "$min_vram_mib" ]]; then
      append_check "PASS" "vram_minimum" "${vram_mib}MiB >= ${min_vram_mib}MiB"
    else
      append_check "FAIL" "vram_minimum" "VRAM detectada ${vram_mib:-desconocida}MiB < ${min_vram_mib}MiB"
    fi
  fi
else
  append_check "FAIL" "nvidia_smi" "nvidia-smi no disponible; driver NVIDIA no validado."
fi

if command -v glxinfo >/dev/null 2>&1; then
  renderer="$(glxinfo -B 2>/dev/null | awk -F: '/OpenGL renderer string/ {gsub(/^[[:space:]]+/, "", $2); print $2; exit}' || true)"
  if [[ -z "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]]; then
    append_check "WARN" "gl_renderer" "Sin sesion grafica; no se valida renderer OpenGL."
  elif [[ -z "$renderer" ]]; then
    append_check "WARN" "gl_renderer" "glxinfo no devolvio renderer."
  elif [[ "$renderer" =~ llvmpipe|softpipe|Software ]]; then
    append_check "FAIL" "gl_renderer" "$renderer"
  else
    append_check "PASS" "gl_renderer" "$renderer"
  fi
else
  append_check "WARN" "command_glxinfo" "mesa-utils/glxinfo no disponible."
fi

if command -v docker >/dev/null 2>&1; then
  if docker info >/dev/null 2>&1; then
    append_check "PASS" "docker" "Docker accesible para el usuario actual."
    docker_runtimes="$(docker info --format '{{json .Runtimes}}' 2>/dev/null || true)"
    if [[ "$docker_runtimes" == *'"nvidia"'* ]] && command -v nvidia-ctk >/dev/null 2>&1; then
      append_check "PASS" "nvidia_container_toolkit" "Runtime nvidia y nvidia-ctk disponibles."
    else
      append_check "FAIL" "nvidia_container_toolkit" "Docker no puede exponer la GPU. Ejecutar scripts/configure_nvidia_container_toolkit.sh con sudo y repetir el doctor."
    fi
    docker_cache_mib="$(timeout 10 docker system df --format '{{json .}}' 2>/dev/null | python3 -c 'import json,re,sys
units={"B":1/1048576,"kB":1/1024,"KB":1/1024,"MB":1,"GB":1024,"TB":1048576}
value=0.0
for line in sys.stdin:
    try: row=json.loads(line)
    except Exception: continue
    if row.get("Type") == "Build Cache":
        m=re.match(r"([0-9.]+)\s*([A-Za-z]+)", str(row.get("Size", "0B")))
        if m: value=float(m.group(1))*units.get(m.group(2),0)
print(int(value))' || true)"
    max_docker_build_cache_mib=$((max_docker_build_cache_gib * 1024))
    if [[ "$docker_cache_mib" =~ ^[0-9]+$ ]]; then
      if [[ "$docker_cache_mib" -le "$max_docker_build_cache_mib" ]]; then
        append_check "PASS" "docker_build_cache" "${docker_cache_mib}MiB <= ${max_docker_build_cache_gib}GiB"
      else
        append_check "WARN" "docker_build_cache" "${docker_cache_mib}MiB > ${max_docker_build_cache_gib}GiB; ejecutar docker builder prune si no se necesita cache"
      fi
    else
      append_check "WARN" "docker_build_cache" "No se pudo medir Docker BuildKit cache."
    fi
  else
    append_check "WARN" "docker" "Docker instalado pero no accesible para el usuario actual."
  fi
else
  append_check "WARN" "docker" "Docker no disponible."
fi

if command -v ros2 >/dev/null 2>&1 || [[ -x /opt/ros/humble/bin/ros2 ]]; then
  append_check "PASS" "ros2" "ros2 CLI disponible."
else
  append_check "WARN" "ros2" "ros2 CLI no visible; ejecutar bootstrap ROS antes de gates finales."
fi

if command -v rviz2 >/dev/null 2>&1 || [[ -x /opt/ros/humble/bin/rviz2 ]]; then
  append_check "PASS" "rviz2" "rviz2 disponible."
else
  append_check "WARN" "rviz2" "rviz2 no disponible."
fi

if command -v gz >/dev/null 2>&1 || command -v gazebo >/dev/null 2>&1 || [[ -x /usr/bin/gazebo ]]; then
  append_check "PASS" "gazebo" "Gazebo/gz disponible."
else
  append_check "WARN" "gazebo" "Gazebo/gz no disponible."
fi

summary_json="$output_dir/accelerated_host_summary.json"
summary_txt="$output_dir/accelerated_host_summary.txt"
python3 - <<'PY' "$checks_file" "$summary_json" "$summary_txt" "$status" "$expected_gpu_regex" "$min_vram_mib" "$min_root_total_gib" "$min_root_free_gib" "$max_docker_build_cache_gib"
import json
import pathlib
import sys

checks = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
payload = {
    "overall_status": sys.argv[4],
    "profile": "ubuntu_accelerated_host",
    "expected_gpu_regex": sys.argv[5],
    "min_gpu_memory_mib": int(sys.argv[6]),
    "min_root_total_gib": int(sys.argv[7]),
    "min_root_free_gib": int(sys.argv[8]),
    "max_docker_build_cache_gib": int(sys.argv[9]),
    "checks": checks,
}
pathlib.Path(sys.argv[2]).write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
pathlib.Path(sys.argv[3]).write_text("\n".join(f"[{c['status']}] {c['name']}: {c['detail']}" for c in checks) + "\n", encoding="utf-8")
print(json.dumps(payload, ensure_ascii=False, indent=2))
PY

case "$status" in
  PASS) exit 0 ;;
  WARN) exit 2 ;;
  *) exit 1 ;;
esac
