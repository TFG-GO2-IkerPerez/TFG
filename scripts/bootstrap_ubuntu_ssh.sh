#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
config_dir="/etc/ssh/sshd_config.d"
managed_config="$config_dir/90-tfg-remote.conf"
mode="enable-password"

if [[ "${1:-}" == "--disable-password" ]]; then
  mode="disable-password"
elif [[ -n "${1:-}" ]]; then
  echo "Uso: ./scripts/bootstrap_ubuntu_ssh.sh [--disable-password]" >&2
  exit 1
fi

if [[ ! -f /etc/os-release ]]; then
  echo "No existe /etc/os-release." >&2
  exit 1
fi

# shellcheck disable=SC1091
. /etc/os-release

if [[ "${ID:-}" != "ubuntu" ]]; then
  echo "Este script esta pensado para Ubuntu. Detectado: ${PRETTY_NAME:-desconocido}." >&2
fi

target_user="${SUDO_USER:-$(id -un)}"
target_home="$(getent passwd "$target_user" | cut -d: -f6)"
if [[ -z "$target_home" ]]; then
  echo "No se ha podido resolver el HOME del usuario $target_user." >&2
  exit 1
fi

phase() {
  printf '\n[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"
}

write_history_block() {
  local bashrc_path="$target_home/.bashrc"
  local start_marker="# >>> TFG SSH history >>>"
  local end_marker="# <<< TFG SSH history <<<"
  local tmp_file
  tmp_file="$(mktemp)"

  if [[ -f "$bashrc_path" ]]; then
    awk -v start="$start_marker" -v end="$end_marker" '
      $0 == start {skip=1; next}
      $0 == end {skip=0; next}
      skip != 1 {print}
    ' "$bashrc_path" >"$tmp_file"
  fi

  cat <<EOF >>"$tmp_file"
$start_marker
export HISTSIZE=100000
export HISTFILESIZE=200000
export HISTTIMEFORMAT='%F %T '
case ";\${PROMPT_COMMAND:-};" in
  *";history -a;"*) ;;
  *) PROMPT_COMMAND="history -a\${PROMPT_COMMAND:+;\$PROMPT_COMMAND}" ;;
esac
$end_marker
EOF

  install -m 0644 "$tmp_file" "$bashrc_path"
  chown "$target_user":"$target_user" "$bashrc_path"
  rm -f "$tmp_file"
}

write_sshd_config() {
  local password_setting="$1"
  sudo install -d -m 0755 "$config_dir"
  sudo tee "$managed_config" >/dev/null <<EOF
PubkeyAuthentication yes
PasswordAuthentication $password_setting
KbdInteractiveAuthentication no
ChallengeResponseAuthentication no
PermitRootLogin no
UsePAM yes
AllowUsers $target_user
EOF
  sudo chmod 0644 "$managed_config"
}

phase "Instalando y habilitando OpenSSH"
sudo apt-get update
sudo apt-get install -y openssh-server ufw
sudo systemctl enable --now ssh

if [[ "$mode" == "disable-password" ]]; then
  phase "Deshabilitando autenticacion por password"
  write_sshd_config "no"
else
  phase "Habilitando autenticacion por clave publica y password para bootstrap"
  write_sshd_config "yes"
fi

phase "Validando configuracion de sshd"
sudo sshd -t
sudo systemctl restart ssh

phase "Aplicando firewall basico"
sudo ufw default deny incoming
sudo ufw allow 22/tcp
sudo ufw --force enable

phase "Activando historial bash con timestamps y flush inmediato"
write_history_block

phase "Resumen de red"
printf 'Usuario remoto: %s\n' "$target_user"
printf 'Hostname corto: %s\n' "$(hostname)"
printf 'Hostname FQDN: %s\n' "$(hostname -f 2>/dev/null || hostname)"
printf 'IPv4 locales: %s\n' "$(hostname -I 2>/dev/null | xargs || echo 'desconocida')"

if [[ "$mode" == "disable-password" ]]; then
  cat <<'EOF'

PasswordAuthentication ya esta en no.
Comprueba el acceso por clave desde el PC remoto y luego ejecuta:
  ./scripts/doctor_ssh_access.sh
EOF
else
  cat <<'EOF'

SSH base preparado.
Siguientes pasos recomendados:
  1. Ejecutar el bootstrap del cliente Windows para cargar la clave publica.
  2. Probar acceso por clave desde el otro PC.
  3. Ejecutar ./scripts/bootstrap_ubuntu_ssh.sh --disable-password
  4. Ejecutar ./scripts/doctor_ssh_access.sh
EOF
fi
