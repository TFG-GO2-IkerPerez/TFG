#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# shellcheck disable=SC1091
source "$repo_root/scripts/lib/bootstrap_common.sh"
prepare_log_dir "$repo_root/var/bootstrap_logs"

auth_key="${TAILSCALE_AUTHKEY:-}"
login_timeout="${TFG_TAILSCALE_LOGIN_TIMEOUT:-120}"
accept_dns="${TFG_TAILSCALE_ACCEPT_DNS:-false}"

usage() {
  cat <<EOF
Uso:
  ./scripts/bootstrap_ubuntu_tailscale.sh [--auth-key KEY] [--login-timeout SEGUNDOS] [--accept-dns true|false]

Defaults:
  --auth-key lee TAILSCALE_AUTHKEY si existe.
  --login-timeout $login_timeout
  --accept-dns $accept_dns
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --auth-key)
      [[ $# -ge 2 ]] || { echo "Falta valor para --auth-key" >&2; exit 1; }
      auth_key="$2"
      shift 2
      ;;
    --login-timeout)
      [[ $# -ge 2 ]] || { echo "Falta valor para --login-timeout" >&2; exit 1; }
      login_timeout="$2"
      shift 2
      ;;
    --accept-dns)
      [[ $# -ge 2 ]] || { echo "Falta valor para --accept-dns" >&2; exit 1; }
      accept_dns="$2"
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

if [[ "$(uname -s)" != "Linux" ]]; then
  fail "Tailscale bootstrap solo soporta Linux."
  write_summary_files "$repo_root/var/host_audit/latest" "bootstrap_tailscale_summary"
  exit 1
fi

if [[ ! -f /etc/os-release ]]; then
  fail "No existe /etc/os-release."
  write_summary_files "$repo_root/var/host_audit/latest" "bootstrap_tailscale_summary"
  exit 1
fi

# shellcheck disable=SC1091
. /etc/os-release
if [[ "${ID:-}" != "ubuntu" ]]; then
  fail "Este script esta preparado para Ubuntu. Detectado: ${PRETTY_NAME:-desconocido}."
  write_summary_files "$repo_root/var/host_audit/latest" "bootstrap_tailscale_summary"
  exit 1
fi

phase "Instalando Tailscale"
apt_root update
apt_root install -y ca-certificates curl gnupg lsb-release

run_root install -d -m 0755 /etc/apt/keyrings
if [[ ! -f /etc/apt/keyrings/tailscale-archive-keyring.gpg ]]; then
  curl -fsSL "https://pkgs.tailscale.com/stable/ubuntu/${VERSION_CODENAME:-jammy}.noarmor.gpg" | \
    run_root tee /etc/apt/keyrings/tailscale-archive-keyring.gpg >/dev/null
  run_root chmod 0644 /etc/apt/keyrings/tailscale-archive-keyring.gpg
fi

curl -fsSL "https://pkgs.tailscale.com/stable/ubuntu/${VERSION_CODENAME:-jammy}.tailscale-keyring.list" | \
  run_root tee /etc/apt/sources.list.d/tailscale.list >/dev/null

apt_root update
apt_root install -y tailscale
run_root systemctl enable --now tailscaled
pass "tailscaled instalado y habilitado."

if tailscale status >/dev/null 2>&1; then
  pass "Tailscale ya esta autenticado."
else
  hostname_arg="tfg-$(hostname | tr -cd '[:alnum:]-' | tr '[:upper:]' '[:lower:]')"
  if [[ -n "$auth_key" ]]; then
    phase "Autenticando Tailscale con TAILSCALE_AUTHKEY"
    if run_root tailscale up --auth-key "$auth_key" --accept-dns="$accept_dns" --hostname "$hostname_arg"; then
      pass "Tailscale autenticado con auth key."
    else
      warn "tailscale up con auth key no ha completado. Revisa la clave o la red."
    fi
  elif [[ -t 0 && -t 1 ]]; then
    phase "Login interactivo Tailscale opcional"
    cat <<EOF
No existe TAILSCALE_AUTHKEY.
Pulsa Enter para saltar Tailscale y continuar, o escribe "login" para abrir login interactivo durante ${login_timeout}s.
EOF
    printf 'Tailscale [Enter=skip, login=abrir URL]: '
    IFS= read -r tailscale_choice || true
    if [[ "$tailscale_choice" != "login" ]]; then
      pending "Tailscale instalado pero pendiente de login. Ejecuta: sudo tailscale up --accept-dns=$accept_dns --hostname $hostname_arg"
      write_summary_files "$repo_root/var/host_audit/latest" "bootstrap_tailscale_summary"
      bootstrap_exit_code
      exit $?
    fi
    set +e
    if [[ "$(id -u)" -eq 0 ]]; then
      timeout --foreground "$login_timeout" tailscale up --accept-dns="$accept_dns" --hostname "$hostname_arg"
      rc=$?
    elif [[ -n "${TFG_SUDO_PASSWORD:-}" ]]; then
      printf '%s\n' "$TFG_SUDO_PASSWORD" | timeout --foreground "$login_timeout" sudo -S -p "" tailscale up --accept-dns="$accept_dns" --hostname "$hostname_arg"
      rc=$?
    else
      timeout --foreground "$login_timeout" sudo tailscale up --accept-dns="$accept_dns" --hostname "$hostname_arg"
      rc=$?
    fi
    set -e
    if [[ "$rc" -eq 0 ]]; then
      pass "Tailscale autenticado por login interactivo."
    else
      pending "Tailscale instalado pero pendiente de login. Ejecuta: sudo tailscale up --accept-dns=$accept_dns --hostname $hostname_arg"
    fi
  else
    pending "Tailscale instalado pero sin login. Define TAILSCALE_AUTHKEY o ejecuta sudo tailscale up en una terminal interactiva."
  fi
fi

phase "Estado Tailscale"
tailscale status 2>/dev/null || true
tailscale ip -4 2>/dev/null || true

write_summary_files "$repo_root/var/host_audit/latest" "bootstrap_tailscale_summary"
bootstrap_exit_code
exit $?
