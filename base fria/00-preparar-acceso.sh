#!/usr/bin/env bash
set -euo pipefail

state_dir="${TFG_COLD_ACCESS_STATE:-$HOME/.local/state/tfg-cold-access}"
log_dir="$state_dir/logs"
latest_dir="$state_dir/latest"
mkdir -p "$log_dir" "$latest_dir"
log_file="$log_dir/$(date '+%Y%m%d-%H%M%S')-00-preparar-acceso.log"
exec > >(tee -a "$log_file") 2>&1

target_user="${SUDO_USER:-$USER}"
target_home="$(getent passwd "$target_user" | cut -d: -f6)"
tailscale_authkey="${TAILSCALE_AUTHKEY:-}"
tailscale_accept_dns="${TFG_TAILSCALE_ACCEPT_DNS:-false}"
tailscale_timeout="${TFG_TAILSCALE_LOGIN_TIMEOUT:-120}"
apt_lock_timeout="${TFG_APT_LOCK_TIMEOUT:-300}"
script_lock_timeout="${TFG_COLD_ACCESS_LOCK_TIMEOUT:-300}"

phase() { printf '\n[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"; }
pass() { printf '[PASS] %s\n' "$*"; }
warn() { printf '[WARN] %s\n' "$*"; }

script_lock_file="$state_dir/run.lock"
exec 9>"$script_lock_file"
if ! flock -w "$script_lock_timeout" 9; then
  echo "[FAIL] Otro tfg-cold-access sigue en curso. Espera a que acabe o cierra el proceso anterior." >&2
  exit 1
fi

run_root() {
  if [[ "$(id -u)" -eq 0 ]]; then
    "$@"
  elif [[ -n "${TFG_SUDO_PASSWORD:-}" ]]; then
    printf '%s\n' "$TFG_SUDO_PASSWORD" | sudo -S -p "" -v
    sudo -n "$@"
  else
    sudo "$@"
  fi
}

apt_root() {
  DEBIAN_FRONTEND=noninteractive run_root apt-get \
    -o Dpkg::Use-Pty=0 \
    -o APT::Color=0 \
    -o DPkg::Lock::Timeout="$apt_lock_timeout" \
    "$@"
}

write_summary() {
  {
    printf 'status=%s\n' "$1"
    printf 'user=%s\n' "$target_user"
    printf 'log=%s\n' "$log_file"
    printf 'ips=%s\n' "$(hostname -I 2>/dev/null || true)"
    printf 'tailscale_ip=%s\n' "$(tailscale ip -4 2>/dev/null | sed -n '1p' || true)"
    printf 'ssh_fingerprint=%s\n' "$(ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub 2>/dev/null || true)"
  } >"$latest_dir/tfg_cold_access_summary.txt"
}

phase "Base fria 00: acceso LAN + VPN"
if [[ ! -f /etc/os-release ]]; then
  echo "No existe /etc/os-release. Este script espera Ubuntu." >&2
  write_summary "FAIL"
  exit 1
fi

# shellcheck disable=SC1091
. /etc/os-release
if [[ "${ID:-}" != "ubuntu" ]]; then
  echo "Host no soportado: ${PRETTY_NAME:-desconocido}" >&2
  write_summary "FAIL"
  exit 1
fi

phase "Instalando SSH, UFW y prerequisitos"
apt_root update
apt_root install -y openssh-server ufw curl ca-certificates gnupg lsb-release

phase "Configurando SSH seguro de arranque"
run_root install -d -m 0755 /etc/ssh/sshd_config.d
tmp_sshd="$(mktemp)"
cat >"$tmp_sshd" <<EOF
PermitRootLogin no
PasswordAuthentication yes
PubkeyAuthentication yes
AllowUsers $target_user
EOF
run_root install -m 0644 "$tmp_sshd" /etc/ssh/sshd_config.d/99-tfg-cold-access.conf
rm -f "$tmp_sshd"
run_root systemctl enable --now ssh
run_root systemctl restart ssh
pass "SSH activo para $target_user."

phase "Clave publica SSH opcional"
ssh_public_key="${TFG_SSH_PUBLIC_KEY:-}"
if [[ -z "$ssh_public_key" && -t 0 ]]; then
  printf 'Pega tu clave publica SSH o deja vacio para omitir: '
  IFS= read -r ssh_public_key || true
fi
if [[ -n "$ssh_public_key" ]]; then
  install -d -m 0700 "$target_home/.ssh"
  touch "$target_home/.ssh/authorized_keys"
  chmod 0600 "$target_home/.ssh/authorized_keys"
  if ! grep -qxF "$ssh_public_key" "$target_home/.ssh/authorized_keys"; then
    printf '%s\n' "$ssh_public_key" >>"$target_home/.ssh/authorized_keys"
  fi
  run_root chown -R "$target_user:$target_user" "$target_home/.ssh"
  pass "Clave publica instalada."
else
  warn "No se instalo clave publica. Queda password SSH temporal."
fi

phase "Firewall"
run_root ufw allow OpenSSH >/dev/null || true
if run_root ufw status | grep -qi inactive; then
  yes | run_root ufw enable >/dev/null || true
fi
run_root ufw status verbose || true

phase "Instalando Tailscale"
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
pass "tailscaled activo."

if tailscale status >/dev/null 2>&1; then
  pass "Tailscale ya autenticado."
elif [[ -n "$tailscale_authkey" ]]; then
  hostname_arg="tfg-$(hostname | tr -cd '[:alnum:]-' | tr '[:upper:]' '[:lower:]')"
  if run_root tailscale up --auth-key "$tailscale_authkey" --accept-dns="$tailscale_accept_dns" --hostname "$hostname_arg"; then
    pass "Tailscale autenticado con TAILSCALE_AUTHKEY."
  else
    warn "No se completo tailscale up con auth key."
  fi
elif [[ -t 0 ]]; then
  hostname_arg="tfg-$(hostname | tr -cd '[:alnum:]-' | tr '[:upper:]' '[:lower:]')"
  warn "No hay TAILSCALE_AUTHKEY."
  printf 'Tailscale [Enter=skip, login=abrir URL durante %ss]: ' "$tailscale_timeout"
  IFS= read -r tailscale_choice || true
  if [[ "$tailscale_choice" == "login" ]]; then
    set +e
    if [[ "$(id -u)" -eq 0 ]]; then
      timeout --foreground "$tailscale_timeout" tailscale up --accept-dns="$tailscale_accept_dns" --hostname "$hostname_arg"
      rc=$?
    elif [[ -n "${TFG_SUDO_PASSWORD:-}" ]]; then
      printf '%s\n' "$TFG_SUDO_PASSWORD" | timeout --foreground "$tailscale_timeout" sudo -S -p "" tailscale up --accept-dns="$tailscale_accept_dns" --hostname "$hostname_arg"
      rc=$?
    else
      timeout --foreground "$tailscale_timeout" sudo tailscale up --accept-dns="$tailscale_accept_dns" --hostname "$hostname_arg"
      rc=$?
    fi
    set -e
    if [[ "$rc" -ne 0 ]]; then
      warn "Tailscale queda instalado pero pendiente de login."
    fi
  else
    warn "Tailscale saltado por el usuario. Queda instalado pero pendiente de login."
  fi
else
  warn "Tailscale instalado sin login. Exporta TAILSCALE_AUTHKEY o ejecuta sudo tailscale up."
fi

phase "Resumen de acceso"
hostname -I || true
ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub 2>/dev/null || true
tailscale ip -4 2>/dev/null || true
write_summary "PASS"

cat <<EOF

[PASS] Base fria 00 completada
Log:     $log_file
Resumen: $latest_dir/tfg_cold_access_summary.txt

Siguiente paso desde Windows:
  ssh $target_user@<ip-lan-o-tailscale>

Despues, en Ubuntu:
  bash ~/base\\ fria/01-instalar-stack-tfg.sh
EOF
