#!/usr/bin/env bash
set -euo pipefail

reboot_after="false"

usage() {
  cat <<EOF
Uso:
  ./scripts/prepare_ubuntu_no_nomodeset_trial.sh [--reboot]

Prepara una prueba de arranque sin nomodeset de un solo uso:
- mantiene el arranque normal estable con nomodeset
- bloquea nouveau para evitar problemas con la NVIDIA 920M
- crea una entrada GRUB "Ubuntu TFG no-nomodeset test"
- programa esa entrada solo para el proximo arranque

Si la prueba falla, el arranque siguiente vuelve al default estable.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --reboot)
      reboot_after="true"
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
else
  SUDO="sudo"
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

root_uuid="$(findmnt -no UUID /)"
kernel="$(readlink -f /boot/vmlinuz | xargs basename)"
initrd="$(readlink -f /boot/initrd.img | xargs basename)"

if [[ -z "$root_uuid" || -z "$kernel" || -z "$initrd" ]]; then
  echo "No se pudo resolver root UUID/kernel/initrd." >&2
  exit 1
fi

phase "Instalando paquetes graficos base"
run_root apt-get update
run_root apt-get install -y \
  efibootmgr \
  grub-efi-amd64 \
  linux-firmware \
  libgl1-mesa-dri \
  libglx-mesa0 \
  mesa-utils \
  xserver-xorg-video-intel

phase "Bloqueando nouveau para la prueba sin nomodeset"
run_root tee /etc/modprobe.d/tfg-blacklist-nouveau.conf >/dev/null <<'EOF'
blacklist nouveau
options nouveau modeset=0
EOF
run_root update-initramfs -u -k all

phase "Configurando GRUB default estable con nomodeset y saved default"
backup="/etc/default/grub.tfg-no-nomodeset-trial-backup-$(date '+%Y%m%d-%H%M%S')"
run_root cp /etc/default/grub "$backup"
python3 - <<'PY' | run_root tee /etc/default/grub >/dev/null
from __future__ import annotations

from pathlib import Path
import shlex

path = Path("/etc/default/grub")
lines = path.read_text(encoding="utf-8").splitlines()
seen: set[str] = set()
out: list[str] = []

def stable_cmdline(value: str) -> str:
    try:
        tokens = shlex.split(value)
    except ValueError:
        tokens = value.strip().strip('"').split()
    tokens = [token for token in tokens if token and token not in {"nouveau.modeset=0", "modprobe.blacklist=nouveau", "i915.modeset=1"}]
    if "nomodeset" not in tokens:
        tokens.insert(0, "nomodeset")
    if "quiet" not in tokens:
        tokens.append("quiet")
    if "splash" not in tokens:
        tokens.append("splash")
    return shlex.join(tokens)

for line in lines:
    if line.startswith("GRUB_DEFAULT="):
        out.append("GRUB_DEFAULT=saved")
        seen.add("GRUB_DEFAULT")
    elif line.startswith("GRUB_SAVEDEFAULT="):
        out.append("GRUB_SAVEDEFAULT=false")
        seen.add("GRUB_SAVEDEFAULT")
    elif line.startswith("GRUB_TIMEOUT_STYLE="):
        out.append("GRUB_TIMEOUT_STYLE=menu")
        seen.add("GRUB_TIMEOUT_STYLE")
    elif line.startswith("GRUB_TIMEOUT="):
        out.append("GRUB_TIMEOUT=5")
        seen.add("GRUB_TIMEOUT")
    elif line.startswith("GRUB_CMDLINE_LINUX_DEFAULT="):
        _, value = line.split("=", 1)
        out.append(f'GRUB_CMDLINE_LINUX_DEFAULT="{stable_cmdline(value)}"')
        seen.add("GRUB_CMDLINE_LINUX_DEFAULT")
    elif line.startswith("GRUB_DISABLE_OS_PROBER="):
        out.append("GRUB_DISABLE_OS_PROBER=true")
        seen.add("GRUB_DISABLE_OS_PROBER")
    else:
        out.append(line)

defaults = {
    "GRUB_DEFAULT": "GRUB_DEFAULT=saved",
    "GRUB_SAVEDEFAULT": "GRUB_SAVEDEFAULT=false",
    "GRUB_TIMEOUT_STYLE": "GRUB_TIMEOUT_STYLE=menu",
    "GRUB_TIMEOUT": "GRUB_TIMEOUT=5",
    "GRUB_CMDLINE_LINUX_DEFAULT": 'GRUB_CMDLINE_LINUX_DEFAULT="nomodeset quiet splash"',
    "GRUB_DISABLE_OS_PROBER": "GRUB_DISABLE_OS_PROBER=true",
}
for key, line in defaults.items():
    if key not in seen:
        out.append(line)

print("\n".join(out) + "\n", end="")
PY

phase "Creando entrada GRUB de prueba sin nomodeset"
run_root tee /etc/grub.d/41_tfg_no_nomodeset >/dev/null <<EOF
#!/bin/sh
exec tail -n +3 \$0
menuentry 'Ubuntu TFG no-nomodeset test' --id tfg-no-nomodeset {
    recordfail
    load_video
    gfxmode \$linux_gfx_mode
    insmod gzio
    insmod part_gpt
    insmod ext2
    search --no-floppy --fs-uuid --set=root $root_uuid
    linux /boot/$kernel root=UUID=$root_uuid ro i915.modeset=1 nouveau.modeset=0 modprobe.blacklist=nouveau quiet splash
    initrd /boot/$initrd
}
EOF
run_root chmod +x /etc/grub.d/41_tfg_no_nomodeset

phase "Actualizando GRUB y programando prueba de un solo uso"
run_root update-grub
run_root grub-set-default 0
run_root grub-reboot tfg-no-nomodeset

cat <<EOF

[PASS] Prueba sin nomodeset programada para el proximo arranque.
Backup GRUB: $backup

Si arranca bien, valida:
  cat /proc/cmdline
  ./scripts/doctor_ubuntu_graphics_accel.sh

Si no arranca, apaga/enciende y selecciona el arranque normal de Ubuntu.
El default normal mantiene nomodeset.
EOF

if [[ "$reboot_after" == "true" ]]; then
  phase "Reiniciando para probar sin nomodeset"
  run_root reboot
fi
