#!/usr/bin/env bash
set -euo pipefail

clean_efi="false"
timeout_seconds="3"
label="Ubuntu TFG"
disk="/dev/sda"
esp_part="1"

usage() {
  cat <<EOF
Uso:
  ./scripts/repair_ubuntu_boot_nomodeset.sh [--clean-efi] [--timeout segundos]

Repara el arranque UEFI/GRUB de la Ubuntu nativa:
- hace persistente nomodeset
- muestra GRUB unos segundos como rescate
- reinstala GRUB en /boot/efi
- crea una entrada UEFI limpia llamada "Ubuntu TFG"
- pone esa entrada primera en BootOrder

Con --clean-efi elimina entradas UEFI Linux antiguas/duplicadas y deja USB/DVD/red.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --clean-efi)
      clean_efi="true"
      shift
      ;;
    --timeout)
      [[ $# -ge 2 ]] || { echo "Falta valor para --timeout" >&2; exit 1; }
      timeout_seconds="$2"
      shift 2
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

if [[ ! -d /sys/firmware/efi ]]; then
  echo "Este script espera arranque UEFI. No se detecta /sys/firmware/efi." >&2
  exit 1
fi

if [[ ! -d /boot/efi/EFI/ubuntu ]]; then
  echo "No existe /boot/efi/EFI/ubuntu. Revisa el montaje de la ESP." >&2
  exit 1
fi

phase "Backup de GRUB"
backup="/etc/default/grub.tfg-boot-backup-$(date '+%Y%m%d-%H%M%S')"
run_root cp /etc/default/grub "$backup"
echo "Backup: $backup"

phase "Persistiendo nomodeset y menu GRUB de rescate"
python3 - "$timeout_seconds" <<'PY' | run_root tee /etc/default/grub >/dev/null
from __future__ import annotations

from pathlib import Path
import shlex
import sys

timeout = sys.argv[1]
path = Path("/etc/default/grub")
lines = path.read_text(encoding="utf-8").splitlines()
seen: set[str] = set()
out: list[str] = []

def render_cmdline(value: str) -> str:
    try:
        tokens = shlex.split(value)
    except ValueError:
        tokens = value.strip().strip('"').split()
    tokens = [token for token in tokens if token]
    if "nomodeset" not in tokens:
        tokens.insert(0, "nomodeset")
    if "quiet" not in tokens:
        tokens.append("quiet")
    if "splash" not in tokens:
        tokens.append("splash")
    return shlex.join(tokens)

for line in lines:
    if line.startswith("GRUB_CMDLINE_LINUX_DEFAULT="):
        _, value = line.split("=", 1)
        out.append(f'GRUB_CMDLINE_LINUX_DEFAULT="{render_cmdline(value)}"')
        seen.add("GRUB_CMDLINE_LINUX_DEFAULT")
    elif line.startswith("GRUB_TIMEOUT_STYLE="):
        out.append("GRUB_TIMEOUT_STYLE=menu")
        seen.add("GRUB_TIMEOUT_STYLE")
    elif line.startswith("GRUB_TIMEOUT="):
        out.append(f"GRUB_TIMEOUT={timeout}")
        seen.add("GRUB_TIMEOUT")
    elif line.startswith("GRUB_DEFAULT="):
        out.append("GRUB_DEFAULT=0")
        seen.add("GRUB_DEFAULT")
    elif line.startswith("GRUB_DISABLE_OS_PROBER="):
        out.append("GRUB_DISABLE_OS_PROBER=true")
        seen.add("GRUB_DISABLE_OS_PROBER")
    else:
        out.append(line)

if "GRUB_CMDLINE_LINUX_DEFAULT" not in seen:
    out.append('GRUB_CMDLINE_LINUX_DEFAULT="nomodeset quiet splash"')
if "GRUB_TIMEOUT_STYLE" not in seen:
    out.append("GRUB_TIMEOUT_STYLE=menu")
if "GRUB_TIMEOUT" not in seen:
    out.append(f"GRUB_TIMEOUT={timeout}")
if "GRUB_DEFAULT" not in seen:
    out.append("GRUB_DEFAULT=0")
if "GRUB_DISABLE_OS_PROBER" not in seen:
    out.append("GRUB_DISABLE_OS_PROBER=true")

print("\n".join(out) + "\n", end="")
PY

phase "Reinstalando GRUB en la ESP"
run_root grub-install --target=x86_64-efi --efi-directory=/boot/efi --bootloader-id=ubuntu --recheck
run_root update-grub

phase "Instalando fallback EFI"
run_root mkdir -p /boot/efi/EFI/BOOT
if [[ -f /boot/efi/EFI/ubuntu/shimx64.efi ]]; then
  run_root cp /boot/efi/EFI/ubuntu/shimx64.efi /boot/efi/EFI/BOOT/BOOTX64.EFI
fi
if [[ -f /boot/efi/EFI/ubuntu/grubx64.efi ]]; then
  run_root cp /boot/efi/EFI/ubuntu/grubx64.efi /boot/efi/EFI/BOOT/grubx64.efi
fi
if [[ -f /boot/efi/EFI/ubuntu/mmx64.efi ]]; then
  run_root cp /boot/efi/EFI/ubuntu/mmx64.efi /boot/efi/EFI/BOOT/mmx64.efi
fi

phase "Creando entrada UEFI limpia"
before="$(efibootmgr | awk '/^Boot[0-9A-Fa-f]{4}/ {id=substr($1,5,4); gsub(/[^0-9A-Fa-f]/,\"\",id); print id}' | sort)"
run_root efibootmgr -c -d "$disk" -p "$esp_part" -L "$label" -l '\EFI\ubuntu\shimx64.efi' >/dev/null
after="$(efibootmgr | awk '/^Boot[0-9A-Fa-f]{4}/ {id=substr($1,5,4); gsub(/[^0-9A-Fa-f]/,\"\",id); print id}' | sort)"
new_boot="$(comm -13 <(printf '%s\n' "$before") <(printf '%s\n' "$after") | tail -n 1)"

if [[ -z "$new_boot" ]]; then
  new_boot="$(efibootmgr | awk -v label="$label" '$0 ~ label {id=substr($1,5,4); gsub(/[^0-9A-Fa-f]/,"",id); print id}' | tail -n 1)"
fi

if [[ -z "$new_boot" ]]; then
  echo "No se pudo identificar la nueva entrada UEFI." >&2
  efibootmgr -v >&2 || true
  exit 1
fi

phase "Fijando BootOrder"
run_root efibootmgr -o "${new_boot},2001,2002,2003" >/dev/null

if [[ "$clean_efi" == "true" ]]; then
  phase "Limpiando entradas UEFI antiguas"
  mapfile -t entries < <(efibootmgr | awk '/^Boot[0-9A-Fa-f]{4}/ {raw=$1; id=substr(raw,5,4); gsub(/[^0-9A-Fa-f]/,"",id); print id}')
  for entry in "${entries[@]}"; do
    case "$entry" in
      "$new_boot"|2001|2002|2003)
        ;;
      *)
        run_root efibootmgr -b "$entry" -B >/dev/null || true
        ;;
    esac
  done
  run_root efibootmgr -o "${new_boot},2001,2002,2003" >/dev/null
fi

phase "Estado final"
efibootmgr -v || true
grep -n 'GRUB_CMDLINE_LINUX_DEFAULT\|GRUB_TIMEOUT_STYLE\|GRUB_TIMEOUT\|GRUB_DEFAULT\|GRUB_DISABLE_OS_PROBER' /etc/default/grub

cat <<EOF

[PASS] Reparacion de boot aplicada.
Siguiente paso recomendado:
  sudo reboot

Despues del reinicio:
  cat /proc/cmdline
  ./scripts/doctor_ubuntu_boot.sh
EOF
