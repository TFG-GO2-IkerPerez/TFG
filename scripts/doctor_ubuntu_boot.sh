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

if [[ -d /sys/firmware/efi ]]; then
  append_check "PASS" "boot:mode" "UEFI"
else
  append_check "FAIL" "boot:mode" "No UEFI"
fi

cmdline="$(cat /proc/cmdline)"
if grep -qw nomodeset /proc/cmdline; then
  append_check "PASS" "kernel:nomodeset" "$cmdline"
else
  append_check "WARN" "kernel:nomodeset" "$cmdline"
fi

if findmnt /boot/efi >/dev/null 2>&1; then
  append_check "PASS" "mount:/boot/efi" "$(findmnt -no SOURCE,FSTYPE,OPTIONS /boot/efi)"
else
  append_check "FAIL" "mount:/boot/efi" "No montado"
fi

if [[ -f /boot/efi/EFI/ubuntu/shimx64.efi ]]; then
  append_check "PASS" "efi:ubuntu_shim" "/boot/efi/EFI/ubuntu/shimx64.efi"
else
  append_check "FAIL" "efi:ubuntu_shim" "Falta shimx64.efi"
fi

if [[ -f /boot/efi/EFI/BOOT/BOOTX64.EFI ]]; then
  append_check "PASS" "efi:fallback" "/boot/efi/EFI/BOOT/BOOTX64.EFI"
else
  append_check "WARN" "efi:fallback" "No instalado"
fi

if command -v efibootmgr >/dev/null 2>&1; then
  boot_current="$(efibootmgr | awk -F': ' '/BootCurrent/{print $2}')"
  boot_order="$(efibootmgr | awk -F': ' '/BootOrder/{print $2}')"
  append_check "PASS" "uefi:boot_current" "${boot_current:-desconocido}"
  if [[ "$boot_order" == "$boot_current"* ]]; then
    append_check "PASS" "uefi:boot_order" "$boot_order"
  else
    append_check "WARN" "uefi:boot_order" "BootCurrent=$boot_current BootOrder=$boot_order"
  fi
fi

root_uuid="$(findmnt -no UUID / || true)"
fstab_root="$(awk '$2=="/"{print $1}' /etc/fstab | sed -n '1p')"
if [[ "$fstab_root" == "UUID=$root_uuid" ]]; then
  append_check "PASS" "fstab:root" "$fstab_root"
else
  append_check "WARN" "fstab:root" "fstab=$fstab_root mounted_uuid=$root_uuid"
fi

summary_json="$output_dir/ubuntu_boot_summary.json"
summary_txt="$output_dir/ubuntu_boot_summary.txt"

python3 - <<'PY' "$checks_file" "$summary_json" "$summary_txt" "$status"
import json
import pathlib
import sys

checks = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
report = {"overall_status": sys.argv[4], "profile": "ubuntu_boot", "checks": checks}
pathlib.Path(sys.argv[2]).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
pathlib.Path(sys.argv[3]).write_text("\n".join(f"[{c['status']}] {c['name']}: {c['detail']}" for c in checks) + "\n", encoding="utf-8")
print(json.dumps(report, ensure_ascii=False, indent=2))
PY

[[ "$status" != "FAIL" ]]
