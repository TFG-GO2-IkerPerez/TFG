#!/usr/bin/env bash
set -euo pipefail

reboot_after="false"
remove_nomodeset="false"

usage() {
  cat <<EOF
Uso:
  ./scripts/configure_ubuntu_gpu_acceleration.sh [--remove-nomodeset] [--reboot]

Instala herramientas graficas basicas y prepara grupos video/render.
Solo quita nomodeset si se indica explicitamente --remove-nomodeset.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --reboot)
      reboot_after="true"
      shift
      ;;
    --remove-nomodeset)
      remove_nomodeset="true"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Argumento no reconocido: $1" >&2
      usage >&2
      exit 1
      ;;
  esac
done

if [[ "$(id -u)" -eq 0 ]]; then
  SUDO=""
  target_user="${SUDO_USER:-root}"
else
  SUDO="sudo"
  target_user="$(id -un)"
fi

run_root() {
  if [[ -n "$SUDO" ]]; then
    "$SUDO" "$@"
  else
    "$@"
  fi
}

phase() {
  printf '\n[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"
}

phase "Instalando utilidades graficas"
run_root apt-get update
run_root apt-get install -y \
  mesa-utils \
  mesa-utils-extra \
  mesa-vulkan-drivers \
  vulkan-tools \
  vainfo \
  intel-gpu-tools \
  libgl1-mesa-dri \
  libglx-mesa0 \
  desktop-file-utils

phase "Asegurando grupos video/render para ${target_user}"
run_root usermod -aG video "$target_user"
if getent group render >/dev/null 2>&1; then
  run_root usermod -aG render "$target_user"
fi

if [[ "$remove_nomodeset" == "true" && "$(grep -cw nomodeset /etc/default/grub || true)" -gt 0 ]]; then
  phase "Corrigiendo GRUB: quitar nomodeset"
  backup="/etc/default/grub.tfg-backup-$(date '+%Y%m%d-%H%M%S')"
  run_root cp /etc/default/grub "$backup"
  python3 - <<'PY' | run_root tee /etc/default/grub >/dev/null
from __future__ import annotations

from pathlib import Path
import shlex

path = Path("/etc/default/grub")
lines = path.read_text(encoding="utf-8").splitlines()
updated: list[str] = []

for line in lines:
    if line.startswith(("GRUB_CMDLINE_LINUX_DEFAULT=", "GRUB_CMDLINE_LINUX=")):
        key, value = line.split("=", 1)
        try:
            tokens = shlex.split(value)
        except ValueError:
            tokens = [value.strip().strip('"')]
        filtered = [token for token in tokens if token != "nomodeset"]
        line = f'{key}="{shlex.join(filtered)}"'
    updated.append(line)

print("\n".join(updated) + "\n", end="")
PY
  echo "Backup GRUB: $backup"
  run_root update-grub
else
  echo "No se modifica nomodeset. Para quitarlo usa --remove-nomodeset."
fi

cat <<EOF

[INFO] Configuracion grafica preparada.
[INFO] Si nomodeset sigue activo, prioriza estabilidad de boot sobre aceleracion GPU.
[INFO] Verifica despues con:
  ./scripts/doctor_ubuntu_graphics_accel.sh
EOF

if [[ "$reboot_after" == "true" ]]; then
  phase "Reiniciando host"
  run_root reboot
fi
