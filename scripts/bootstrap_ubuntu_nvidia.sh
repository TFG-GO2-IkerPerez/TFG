#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# shellcheck disable=SC1091
source "$repo_root/scripts/lib/bootstrap_common.sh"
prepare_log_dir "$repo_root/var/bootstrap_logs"

mode="auto-safe"

usage() {
  cat <<EOF
Uso:
  ./scripts/bootstrap_ubuntu_nvidia.sh [--mode auto-safe|prepare-only]

Politica:
  auto-safe     Instala el driver recomendado solo si es seguro hacerlo.
  prepare-only  Instala herramientas de deteccion, pero no instala drivers.

Este script no toca GRUB, no cambia nomodeset y no reinicia.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --mode)
      [[ $# -ge 2 ]] || { echo "Falta valor para --mode" >&2; exit 1; }
      mode="$2"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Opcion no soportada: $1" >&2
      usage >&2
      exit 1
      ;;
  esac
done

if [[ "$mode" != "auto-safe" && "$mode" != "prepare-only" ]]; then
  echo "Modo no soportado: $mode" >&2
  usage >&2
  exit 1
fi

if [[ ! -f /etc/os-release ]]; then
  fail "No existe /etc/os-release."
  write_summary_files "$repo_root/var/host_audit/latest" "bootstrap_nvidia_summary"
  exit 1
fi

# shellcheck disable=SC1091
. /etc/os-release
if [[ "${ID:-}" != "ubuntu" || "${VERSION_ID:-}" != "22.04" ]]; then
  fail "Este script exige Ubuntu 22.04 nativo. Detectado: ${PRETTY_NAME:-desconocido}."
  write_summary_files "$repo_root/var/host_audit/latest" "bootstrap_nvidia_summary"
  exit 1
fi

if grep -qiE "(microsoft|wsl)" /proc/version 2>/dev/null; then
  fail "Este script es para Ubuntu nativo. En WSL usa la configuracion grafica WSL."
  write_summary_files "$repo_root/var/host_audit/latest" "bootstrap_nvidia_summary"
  exit 1
fi

phase "Instalando herramientas NVIDIA seguras"
apt_root update
apt_root install -y ubuntu-drivers-common pciutils mesa-utils mokutil nvidia-prime

if ! lspci -nn | grep -qi nvidia; then
  pass "No se detecta GPU NVIDIA PCI. No hay nada que instalar."
  write_summary_files "$repo_root/var/host_audit/latest" "bootstrap_nvidia_summary"
  exit 0
fi

recommended="$(
  ubuntu-drivers devices 2>/dev/null |
    awk -F: '/driver[[:space:]]*:/ && /recommended/ {gsub(/^[[:space:]]+|[[:space:]]+$/, "", $2); split($2, a, " "); print a[1]; exit}'
)"

if [[ -z "$recommended" ]]; then
  warn "Se detecta NVIDIA, pero ubuntu-drivers no propone driver recomendado."
  write_summary_files "$repo_root/var/host_audit/latest" "bootstrap_nvidia_summary"
  bootstrap_exit_code
  exit $?
fi

pass "Driver NVIDIA recomendado: $recommended"

driver_branch="$(printf '%s' "$recommended" | sed -nE 's/^nvidia-driver-([0-9]+).*/\1/p')"
same_branch_installed=""
if [[ -n "$driver_branch" ]]; then
  same_branch_installed="$(
    {
      dpkg-query -W -f='${binary:Package}\t${Status}\n' \
        "nvidia-driver-${driver_branch}" \
        "nvidia-driver-${driver_branch}-open" 2>/dev/null || true
    } | awk -F '\t' '$2 == "install ok installed" {print $1; exit}'
  )"
fi

if [[ -n "$same_branch_installed" && "$same_branch_installed" != "$recommended" ]]; then
  smi_driver="$(
    {
      nvidia-smi --query-gpu=driver_version --format=csv,noheader 2>/dev/null || true
    } | sed -n '1p' |
      tr -d '[:space:]'
  )"
  if [[ -n "$smi_driver" && -n "$driver_branch" && "$smi_driver" == "$driver_branch".* ]]; then
    pass "$same_branch_installed ya esta activo y nvidia-smi reporta rama $smi_driver; no se cambia a $recommended."
    write_summary_files "$repo_root/var/host_audit/latest" "bootstrap_nvidia_summary"
    bootstrap_exit_code
    exit $?
  fi
fi

if [[ "$mode" == "prepare-only" ]]; then
  pending "Modo prepare-only: no se instala $recommended."
  write_summary_files "$repo_root/var/host_audit/latest" "bootstrap_nvidia_summary"
  bootstrap_exit_code
  exit $?
fi

if grep -qw nomodeset /proc/cmdline; then
  pending "nomodeset esta activo en este arranque; se pospone instalar $recommended para evitar romper un PC con arranque grafico degradado."
  write_summary_files "$repo_root/var/host_audit/latest" "bootstrap_nvidia_summary"
  bootstrap_exit_code
  exit $?
fi

if dpkg -s "$recommended" >/dev/null 2>&1; then
  pass "$recommended ya esta instalado."
else
  phase "Instalando $recommended"
  apt_root install -y "$recommended"
  pending "$recommended instalado. Reinicia manualmente cuando te convenga y ejecuta ./scripts/doctor_ubuntu_nvidia.sh."
fi

write_summary_files "$repo_root/var/host_audit/latest" "bootstrap_nvidia_summary"
bootstrap_exit_code
exit $?
