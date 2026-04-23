#!/usr/bin/env bash
set -euo pipefail

# Stage 0 for a fresh Ubuntu 22.04 host.
# Run this locally from a USB drive to make SSH reachable from the controller PC.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CANONICAL_BASE_FRIA="$SCRIPT_DIR/../../base fria/00-preparar-acceso.sh"
if [[ "${TFG_USE_LEGACY_COLD:-0}" != "1" && -x "$CANONICAL_BASE_FRIA" ]]; then
  exec bash "$CANONICAL_BASE_FRIA" "$@"
fi

if [[ -t 1 ]]; then
  BOLD="$(printf '\033[1m')"
  DIM="$(printf '\033[2m')"
  GREEN="$(printf '\033[32m')"
  YELLOW="$(printf '\033[33m')"
  RED="$(printf '\033[31m')"
  BLUE="$(printf '\033[34m')"
  RESET="$(printf '\033[0m')"
else
  BOLD=""; DIM=""; GREEN=""; YELLOW=""; RED=""; BLUE=""; RESET=""
fi

STATE_ROOT="${XDG_STATE_HOME:-$HOME/.local/state}/tfg-cold-ssh"
LOG_DIR="$STATE_ROOT/logs"
LATEST_DIR="$STATE_ROOT/latest"
mkdir -p "$LOG_DIR" "$LATEST_DIR"
LOG_FILE="$LOG_DIR/tfg-cold-ssh.$(date '+%Y%m%d-%H%M%S').log"

phase() { printf '\n%s[%s] %s%s\n' "$BLUE$BOLD" "$(date '+%H:%M:%S')" "$*" "$RESET"; }
ok() { printf '%s[OK]%s %s\n' "$GREEN" "$RESET" "$*"; }
warn() { printf '%s[WARN]%s %s\n' "$YELLOW" "$RESET" "$*"; }
fail() { printf '%s[FAIL]%s %s\n' "$RED" "$RESET" "$*"; exit 1; }

run_root() {
  if [[ "$(id -u)" -eq 0 ]]; then
    "$@"
  else
    sudo "$@"
  fi
}

run_logged() {
  local label="$1"
  shift
  phase "$label"
  printf '%sLog:%s %s\n' "$DIM" "$RESET" "$LOG_FILE"
  set +e
  "$@" >>"$LOG_FILE" 2>&1
  local code=$?
  set -e
  if [[ "$code" -eq 0 ]]; then
    ok "$label completado."
  else
    fail "$label fallo. Ultimas lineas: $(tail -n 12 "$LOG_FILE" | tr '\n' ' ')"
  fi
}

ask_value() {
  local prompt="$1"
  local answer=""
  read -r -p "$prompt: " answer || true
  printf '%s' "$answer"
}

target_user="${SUDO_USER:-$(id -un)}"
target_home="$(getent passwd "$target_user" | cut -d: -f6)"

[[ -f /etc/os-release ]] || fail "No existe /etc/os-release."
# shellcheck disable=SC1091
. /etc/os-release
[[ "${ID:-}" == "ubuntu" && "${VERSION_ID:-}" == "22.04" ]] || fail "Se requiere Ubuntu 22.04. Detectado: ${PRETTY_NAME:-desconocido}."
grep -qiE "(microsoft|wsl)" /proc/version 2>/dev/null && fail "Este script es para Ubuntu nativo, no WSL."
[[ "$target_user" != "root" ]] || fail "Ejecutalo con tu usuario normal, no como root."

clear 2>/dev/null || true
printf '%sTFG cold SSH%s\n' "$BOLD" "$RESET"
printf 'Prepara SSH minimo para controlar esta Ubuntu desde tu PC.\n'

phase "Validando sudo"
sudo -v
ok "sudo validado."

phase "Clave publica SSH del PC"
printf 'En Windows puedes verla con:\n'
printf "  Get-Content \$env:USERPROFILE\\.ssh\\id_ed25519.pub\n"
public_key="$(ask_value "Pega la clave publica completa, o Enter para usar solo password temporal")"

run_logged "Instalar OpenSSH y firewall" bash -c '
  set -euo pipefail
  sudo env DEBIAN_FRONTEND=noninteractive apt-get -o Dpkg::Use-Pty=0 update
  sudo env DEBIAN_FRONTEND=noninteractive apt-get -o Dpkg::Use-Pty=0 install -y ca-certificates curl openssh-server ufw
'

phase "Configurar authorized_keys"
if [[ -n "$public_key" ]]; then
  if [[ "$public_key" =~ ^ssh-(ed25519|rsa|ecdsa)[[:space:]] ]]; then
    run_root install -d -m 0700 -o "$target_user" -g "$target_user" "$target_home/.ssh"
    run_root touch "$target_home/.ssh/authorized_keys"
    run_root chown "$target_user":"$target_user" "$target_home/.ssh/authorized_keys"
    run_root chmod 0600 "$target_home/.ssh/authorized_keys"
    if run_root grep -qxF "$public_key" "$target_home/.ssh/authorized_keys"; then
      ok "Clave publica ya estaba instalada."
    else
      printf '%s\n' "$public_key" | run_root tee -a "$target_home/.ssh/authorized_keys" >/dev/null
      run_root chown "$target_user":"$target_user" "$target_home/.ssh/authorized_keys"
      ok "Clave publica instalada."
    fi
  else
    warn "La clave pegada no parece valida. SSH queda por password temporal."
  fi
else
  warn "No se instalo clave publica. SSH queda por password temporal."
fi

run_logged "Configurar sshd y UFW" bash -c "
  set -euo pipefail
  sudo install -d -m 0755 /etc/ssh/sshd_config.d
  sudo tee /etc/ssh/sshd_config.d/90-tfg-cold-ssh.conf >/dev/null <<EOF
PubkeyAuthentication yes
PasswordAuthentication yes
KbdInteractiveAuthentication no
ChallengeResponseAuthentication no
PermitRootLogin no
UsePAM yes
AllowUsers $target_user
EOF
  sudo sshd -t
  sudo systemctl enable --now ssh
  sudo systemctl restart ssh
  sudo ufw default deny incoming
  sudo ufw allow OpenSSH
  sudo ufw allow 22/tcp
  sudo ufw --force enable
"

{
  printf 'timestamp=%s\n' "$(date -Is)"
  printf 'user=%s\n' "$target_user"
  printf 'hostname=%s\n' "$(hostname)"
  printf 'ips=%s\n' "$(hostname -I 2>/dev/null | xargs || true)"
  printf 'log=%s\n' "$LOG_FILE"
} >"$LATEST_DIR/tfg_cold_ssh_summary.txt"

phase "Listo"
printf 'Usuario: %s\n' "$target_user"
printf 'Hostname: %s\n' "$(hostname)"
printf 'IPs: %s\n' "$(hostname -I 2>/dev/null | xargs || true)"
if [[ -f /etc/ssh/ssh_host_ed25519_key.pub ]]; then
  printf 'Fingerprint SSH: %s\n' "$(run_root ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub | awk '{print $2}')"
fi
printf '\nDesde Windows:\n'
printf '  ssh %s@<ip-lan>\n' "$target_user"
printf '\nDespues lanza el cold start v2 desde la sesion SSH:\n'
printf '  bash ~/tfg-cold-start-v2.sh\n'
