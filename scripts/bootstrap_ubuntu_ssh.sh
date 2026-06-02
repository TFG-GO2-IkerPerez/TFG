#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck disable=SC1091
source "$repo_root/scripts/lib/bootstrap_common.sh"

config_dir="/etc/ssh/sshd_config.d"
managed_config="$config_dir/90-tfg-remote.conf"
mode="enable-password"
authorized_key_file=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --disable-password)
      mode="disable-password"
      shift
      ;;
    --authorized-key-file)
      authorized_key_file="${2:-}"
      shift 2
      ;;
    *)
      echo "Uso: ./scripts/bootstrap_ubuntu_ssh.sh [--disable-password] [--authorized-key-file <ruta>]" >&2
      exit 1
      ;;
  esac
done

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

install_authorized_key() {
  local key_file="$1"
  if [[ ! -f "$key_file" ]]; then
    fail "No existe el fichero de clave publica: $key_file"
    return 1
  fi

  local key_contents
  key_contents="$(tr -d '\r' <"$key_file")"
  if [[ -z "$key_contents" ]]; then
    fail "La clave publica indicada esta vacia: $key_file"
    return 1
  fi

  run_root install -d -m 0700 -o "$target_user" -g "$target_user" "$target_home/.ssh"
  run_root touch "$target_home/.ssh/authorized_keys"
  run_root chown "$target_user":"$target_user" "$target_home/.ssh/authorized_keys"
  run_root chmod 0600 "$target_home/.ssh/authorized_keys"
  if run_root grep -qxF "$key_contents" "$target_home/.ssh/authorized_keys"; then
    pass "La clave publica ya estaba registrada en authorized_keys."
  else
    printf '%s\n' "$key_contents" | run_root tee -a "$target_home/.ssh/authorized_keys" >/dev/null
    run_root chown "$target_user":"$target_user" "$target_home/.ssh/authorized_keys"
    pass "Clave publica instalada en authorized_keys."
  fi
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

  run_root install -m 0644 "$tmp_file" "$bashrc_path"
  run_root chown "$target_user":"$target_user" "$bashrc_path"
  rm -f "$tmp_file"
}

write_sshd_config() {
  local password_setting="$1"
  run_root install -d -m 0755 "$config_dir"
  run_root tee "$managed_config" >/dev/null <<EOF
PubkeyAuthentication yes
PasswordAuthentication $password_setting
KbdInteractiveAuthentication no
ChallengeResponseAuthentication no
PermitRootLogin no
UsePAM yes
AllowUsers $target_user
EOF
  run_root chmod 0644 "$managed_config"
}

phase "Instalando y habilitando OpenSSH"
apt_root update
apt_root install -y openssh-server ufw
run_root systemctl enable --now ssh

if [[ -n "$authorized_key_file" ]]; then
  phase "Instalando clave publica inicial"
  install_authorized_key "$authorized_key_file"
fi

if [[ "$mode" == "disable-password" ]]; then
  phase "Deshabilitando autenticacion por password"
  write_sshd_config "no"
else
  phase "Habilitando autenticacion por clave publica y password de rescate"
  write_sshd_config "yes"
fi

phase "Validando configuracion de sshd"
run_root sshd -t
run_root systemctl restart ssh

phase "Aplicando firewall basico"
run_root ufw default deny incoming
run_root ufw allow 22/tcp
run_root ufw --force enable

phase "Activando historial bash con timestamps y flush inmediato"
write_history_block

phase "Resumen de red y acceso"
printf 'Usuario remoto: %s\n' "$target_user"
printf 'Hostname corto: %s\n' "$(hostname)"
printf 'Hostname FQDN: %s\n' "$(hostname -f 2>/dev/null || hostname)"
printf 'IPv4 locales: %s\n' "$(hostname -I 2>/dev/null | xargs || echo 'desconocida')"
if [[ -f /etc/ssh/ssh_host_ed25519_key.pub ]]; then
  printf 'Fingerprint ED25519: %s\n' "$(run_root ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub | awk '{print $2}')"
fi

summary_dir="$repo_root/var/host_audit/latest"
write_summary_files "$summary_dir" "bootstrap_ubuntu_ssh_summary"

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
  1. Probar acceso por clave desde el otro PC.
  2. Ejecutar ./scripts/bootstrap_ubuntu_ssh.sh --disable-password
  3. Ejecutar ./scripts/doctor_ssh_access.sh
EOF
fi

bootstrap_exit_code
exit $?
