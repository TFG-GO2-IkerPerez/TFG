#!/usr/bin/env bash
set -euo pipefail

checks_failed=0
checks_warn=0

pass() { echo "[PASS] $1"; }
warn() { echo "[WARN] $1"; checks_warn=$((checks_warn + 1)); }
fail() { echo "[FAIL] $1"; checks_failed=$((checks_failed + 1)); }

if [[ "$(uname -s)" != "Linux" ]]; then
  fail "Este script solo soporta hosts Linux."
else
  pass "Kernel Linux detectado."
fi

if [[ -f /etc/os-release ]]; then
  # shellcheck disable=SC1091
  . /etc/os-release
  if [[ "${ID:-}" == "ubuntu" && "${VERSION_ID:-}" == "22.04" ]]; then
    pass "Ubuntu 22.04 detectado."
  else
    fail "Se esperaba Ubuntu 22.04 y se detecto ${PRETTY_NAME:-desconocido}."
  fi
else
  fail "No existe /etc/os-release."
fi

for command_name in sudo apt-get curl ca-certificates git python3 python3-venv python3-pip; do
  case "$command_name" in
    ca-certificates)
      if dpkg -s ca-certificates >/dev/null 2>&1; then
        pass "Paquete ca-certificates disponible."
      else
        fail "Falta el paquete ca-certificates. Ejecuta: sudo apt-get update && sudo apt-get install -y ca-certificates"
      fi
      ;;
    python3-venv|python3-pip)
      if dpkg -s "$command_name" >/dev/null 2>&1; then
        pass "Paquete $command_name disponible."
      else
        fail "Falta el paquete $command_name. Ejecuta: sudo apt-get update && sudo apt-get install -y $command_name"
      fi
      ;;
    *)
      if command -v "$command_name" >/dev/null 2>&1; then
        pass "Comando $command_name disponible."
      else
        fail "Falta el comando $command_name en PATH."
      fi
      ;;
  esac
done

if command -v systemctl >/dev/null 2>&1; then
  pass "systemctl disponible."
else
  warn "systemctl no esta disponible; Docker puede no integrarse como servicio del sistema."
fi

if (( checks_failed > 0 )); then
  echo "Resumen: $checks_failed FAIL, $checks_warn WARN"
  exit 1
fi

echo "Resumen: 0 FAIL, $checks_warn WARN"
