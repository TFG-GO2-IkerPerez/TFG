#!/usr/bin/env bash
set -euo pipefail

# Stage 1 for a fresh Ubuntu 22.04 native host.
# Run it after scripts/usb/tfg-cold-ssh.sh, normally from your controller PC over SSH.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CANONICAL_BASE_FRIA="$SCRIPT_DIR/../../base fria/01-instalar-stack-tfg.sh"
if [[ "${TFG_USE_LEGACY_COLD:-0}" != "1" && -x "$CANONICAL_BASE_FRIA" ]]; then
  exec bash "$CANONICAL_BASE_FRIA" "$@"
fi

LOCALTFG_URL="${LOCALTFG_URL:-https://github.com/ikerperez12/LOCALTFG.git}"
TFG_URL="${TFG_URL:-https://github.com/TFG-GO2-IkerPerez/TFG.git}"
LOCALTFG_BRANCH="${LOCALTFG_BRANCH:-cx/remote-dev-stack}"
TFG_BRANCH="${TFG_BRANCH:-promote/dual-host-readiness}"
LOCALTFG_PATH="${LOCALTFG_PATH:-$HOME/TFG/LOCAL/LOCALTFG}"
TFG_PATH="${TFG_PATH:-$HOME/TFG/TFG}"

STATE_ROOT="${XDG_STATE_HOME:-$HOME/.local/state}/tfg-cold-start"
LOG_DIR="$STATE_ROOT/logs"
LATEST_DIR="$STATE_ROOT/latest"
WARNINGS=0
FAILURES=0
PENDING=0
COMMON_REPO_PATH=""
PRIVATE_BOOTSTRAP_RUN="false"

mkdir -p "$LOG_DIR" "$LATEST_DIR"
CONSOLE_LOG="$LOG_DIR/tfg-cold-start.$(date '+%Y%m%d-%H%M%S').log"
exec > >(tee -a "$CONSOLE_LOG") 2>&1

if [[ -t 1 ]]; then
  BOLD="$(printf '\033[1m')"
  DIM="$(printf '\033[2m')"
  BLUE="$(printf '\033[34m')"
  GREEN="$(printf '\033[32m')"
  YELLOW="$(printf '\033[33m')"
  RED="$(printf '\033[31m')"
  RESET="$(printf '\033[0m')"
else
  BOLD=""
  DIM=""
  BLUE=""
  GREEN=""
  YELLOW=""
  RED=""
  RESET=""
fi

phase() {
  printf '\n%s[%s] %s%s\n' "$BLUE$BOLD" "$(date '+%Y-%m-%d %H:%M:%S')" "$*" "$RESET"
}

ok() {
  printf '%s[OK]%s %s\n' "$GREEN" "$RESET" "$*"
}

warn() {
  WARNINGS=$((WARNINGS + 1))
  printf '%s[WARN]%s %s\n' "$YELLOW" "$RESET" "$*"
}

fail() {
  FAILURES=$((FAILURES + 1))
  printf '%s[FAIL]%s %s\n' "$RED" "$RESET" "$*"
}

pending() {
  PENDING=$((PENDING + 1))
  printf '%s[PENDING]%s %s\n' "$YELLOW" "$RESET" "$*"
}

fatal() {
  fail "$*"
  write_summary
  exit 1
}

ask_value() {
  local prompt="$1"
  local default_value="$2"
  local answer=""

  if [[ -t 0 ]]; then
    if [[ -r /dev/tty && -w /dev/tty ]]; then
      if [[ -n "$default_value" ]]; then
        printf '%s [%s]: ' "$prompt" "$default_value" >/dev/tty
        IFS= read -r answer </dev/tty || true
        printf '%s' "${answer:-$default_value}"
      else
        printf '%s: ' "$prompt" >/dev/tty
        IFS= read -r answer </dev/tty || true
        printf '%s' "$answer"
      fi
    elif [[ -n "$default_value" ]]; then
      read -r -p "$prompt [$default_value]: " answer || true
      printf '%s' "${answer:-$default_value}"
    else
      read -r -p "$prompt: " answer || true
      printf '%s' "$answer"
    fi
  else
    printf '%s' "$default_value"
  fi
}

read_secret_tty() {
  local prompt="$1"
  local answer=""
  local tty_state=""

  if [[ ! -r /dev/tty || ! -w /dev/tty ]]; then
    fatal "No hay TTY visible para leer un secreto de forma segura."
  fi

  tty_state="$(stty -g </dev/tty)"
  printf '%s: ' "$prompt" >/dev/tty
  stty -echo </dev/tty
  IFS= read -r answer </dev/tty || true
  stty "$tty_state" </dev/tty
  printf '\n' >/dev/tty
  printf '%s' "$answer"
}

run_root() {
  if [[ "${EUID:-$(id -u)}" -eq 0 ]]; then
    "$@"
  else
    sudo "$@"
  fi
}

apt_root() {
  if [[ "${EUID:-$(id -u)}" -eq 0 ]]; then
    env DEBIAN_FRONTEND=noninteractive apt-get -o Dpkg::Use-Pty=0 "$@"
  else
    sudo env DEBIAN_FRONTEND=noninteractive apt-get -o Dpkg::Use-Pty=0 "$@"
  fi
}

run_step() {
  local name="$1"
  shift
  local safe_name log_file
  safe_name="$(printf '%s' "$name" | tr '[:space:]/:' '___')"
  log_file="$LOG_DIR/${safe_name}.$(date '+%Y%m%d-%H%M%S').log"

  phase "$name"
  set +e
  if [[ "${TFG_COLD_START_VERBOSE:-0}" == "1" ]]; then
    "$@" 2>&1 | tee "$log_file"
    local code=${PIPESTATUS[0]}
  else
    printf '%sLog completo:%s %s\n' "$DIM" "$RESET" "$log_file"
    "$@" >"$log_file" 2>&1
    local code=$?
  fi
  set -e

  case "$code" in
    0)
      ok "$name completado."
      ;;
    2)
      pending "$name termino con pendientes no fatales."
      tail -n 20 "$log_file" || true
      ;;
    *)
      fail "$name fallo con codigo $code."
      tail -n 60 "$log_file" || true
      ;;
  esac
}

run_interactive_step() {
  local name="$1"
  shift
  local safe_name log_file
  safe_name="$(printf '%s' "$name" | tr '[:space:]/:' '___')"
  log_file="$LOG_DIR/${safe_name}.$(date '+%Y%m%d-%H%M%S').log"

  phase "$name"
  printf '%sPaso interactivo visible en esta terminal.%s\n' "$DIM" "$RESET"
  printf '%sResumen del paso:%s %s\n' "$DIM" "$RESET" "$log_file"

  cat >"$log_file" <<EOF
interactive_step=$name
timestamp=$(date -Is)
console_log=$CONSOLE_LOG
note=La salida interactiva se muestra en la terminal para no ocultar prompts.
EOF

  set +e
  "$@"
  local code=$?
  set -e

  printf 'exit_code=%s\n' "$code" >>"$log_file"

  case "$code" in
    0)
      ok "$name completado."
      ;;
    2)
      pending "$name termino con pendientes no fatales."
      ;;
    *)
      fail "$name fallo con codigo $code."
      ;;
  esac
}

write_summary() {
  local txt="$LATEST_DIR/tfg_cold_start_summary.txt"
  local json="$LATEST_DIR/tfg_cold_start_summary.json"
  local exit_code=0
  if (( FAILURES > 0 )); then
    exit_code=1
  elif (( WARNINGS > 0 || PENDING > 0 )); then
    exit_code=2
  fi

  cat >"$txt" <<EOF
TFG cold start summary
timestamp=$(date -Is)
exit_code=$exit_code
warnings=$WARNINGS
pending=$PENDING
failures=$FAILURES
log=$CONSOLE_LOG
localtfg_path=$LOCALTFG_PATH
tfg_path=$TFG_PATH
common_repo_path=$COMMON_REPO_PATH
private_bootstrap_run=$PRIVATE_BOOTSTRAP_RUN
EOF

  cat >"$json" <<EOF
{
  "timestamp": "$(date -Is)",
  "exit_code": $exit_code,
  "warnings": $WARNINGS,
  "pending": $PENDING,
  "failures": $FAILURES,
  "log": "$CONSOLE_LOG",
  "localtfg_path": "$LOCALTFG_PATH",
  "tfg_path": "$TFG_PATH",
  "common_repo_path": "$COMMON_REPO_PATH",
  "private_bootstrap_run": "$PRIVATE_BOOTSTRAP_RUN"
}
EOF
}

bootstrap_exit_code() {
  if (( FAILURES > 0 )); then
    return 1
  fi
  if (( WARNINGS > 0 || PENDING > 0 )); then
    return 2
  fi
  return 0
}

target_user() {
  if [[ "${EUID:-$(id -u)}" -eq 0 ]]; then
    printf '%s' "${SUDO_USER:-root}"
  else
    id -un
  fi
}

configure_sudo_keepalive() {
  if sudo -n true >/dev/null 2>&1; then
    ok "sudo ya estaba validado."
  else
    phase "Validando sudo"
    sudo -v
  fi

  ( while true; do sudo -n true >/dev/null 2>&1 || exit 0; sleep 50; done ) &
  SUDO_KEEPALIVE_PID=$!
  trap 'kill "$SUDO_KEEPALIVE_PID" >/dev/null 2>&1 || true' EXIT
}

validate_host() {
  [[ -f /etc/os-release ]] || fatal "No existe /etc/os-release."
  # shellcheck disable=SC1091
  . /etc/os-release

  if [[ "${ID:-}" != "ubuntu" || "${VERSION_ID:-}" != "22.04" ]]; then
    fatal "Este lanzador exige Ubuntu 22.04 nativo. Detectado: ${PRETTY_NAME:-desconocido}."
  fi

  if grep -qiE "(microsoft|wsl)" /proc/version 2>/dev/null; then
    fatal "Este lanzador es para Ubuntu nativo. Para WSL usa scripts/bootstrap_wsl_tfg.ps1."
  fi

  if [[ "$(target_user)" == "root" ]]; then
    fatal "No ejecutes este script como root directo. Ejecutalo con tu usuario normal; el script pedira sudo."
  fi

  ok "Ubuntu 22.04 nativo detectado."
}

probe_url() {
  local url="$1"
  local label="$2"
  if curl -fsSI --connect-timeout 8 "$url" >/dev/null 2>&1; then
    ok "$label accesible."
  else
    warn "$label no responde ahora. Si APT o Git fallan, revisa red/DNS."
  fi
}

install_base_packages() {
  phase "Instalando base minima del host"
  apt_root update
  apt_root install -y ca-certificates curl git gnupg jq lsb-release python3 python3-pip python3-venv
}

install_github_cli_repo() {
  phase "Configurando GitHub CLI"
  run_root install -d -m 0755 /etc/apt/keyrings
  run_root curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg -o /etc/apt/keyrings/githubcli-archive-keyring.gpg
  run_root chmod go+r /etc/apt/keyrings/githubcli-archive-keyring.gpg
  printf 'deb [arch=%s signed-by=/etc/apt/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main\n' \
    "$(dpkg --print-architecture)" | run_root tee /etc/apt/sources.list.d/github-cli.list >/dev/null
  apt_root update
  apt_root install -y gh
}

install_docker_repo_and_engine() {
  # shellcheck disable=SC1091
  . /etc/os-release

  phase "Configurando Docker Engine"
  run_root install -m 0755 -d /etc/apt/keyrings
  run_root curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  run_root chmod a+r /etc/apt/keyrings/docker.asc
  printf 'deb [arch=%s signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu %s stable\n' \
    "$(dpkg --print-architecture)" \
    "${UBUNTU_CODENAME:-$VERSION_CODENAME}" | run_root tee /etc/apt/sources.list.d/docker.list >/dev/null
  apt_root update
  apt_root install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin

  local user_name
  user_name="$(target_user)"
  if getent group docker >/dev/null 2>&1; then
    if id -nG "$user_name" | tr ' ' '\n' | grep -qx docker; then
      ok "El usuario $user_name ya pertenece al grupo docker."
    else
      run_root usermod -aG docker "$user_name"
      pending "Se ha anadido $user_name al grupo docker. Una nueva sesion heredara el socket Docker."
    fi
  fi

  if run_root docker info >/dev/null 2>&1; then
    ok "Docker daemon activo."
  else
    warn "Docker instalado pero el daemon no responde todavia."
  fi
}

ensure_gh_login() {
  phase "Login GitHub"
  if gh auth status -h github.com >/dev/null 2>&1; then
    ok "GitHub CLI ya esta autenticado."
  else
    local expected_login actual_login token code

    if [[ ! -r /dev/tty || ! -w /dev/tty ]]; then
      fatal "No hay TTY visible para completar gh auth login."
    fi
    printf '%s\n' "Se hara login de GitHub por token oculto para evitar navegador y prompts rotos en SSH." >/dev/tty
    printf '%s\n' "El protocolo Git quedara fijado en HTTPS." >/dev/tty
    printf '%s\n' "Usa un PAT clasico con repo, read:org y gist. Si vas a usar GHCR, anade read:packages." >/dev/tty
    printf '\n' >/dev/tty

    expected_login="$(ask_value "Login GitHub esperado (ej. ikerperez12)" "")"
    token="$(read_secret_tty "Token GitHub (entrada oculta)")"
    if [[ -z "$token" ]]; then
      fatal "No se recibio ningun token GitHub."
    fi

    set +e
    printf '%s' "$token" | gh auth login -h github.com --git-protocol https --with-token >/dev/tty 2>&1
    code=$?
    set -e
    token=""
    unset token

    if [[ "$code" -ne 0 ]]; then
      fatal "No se pudo completar gh auth login con token."
    fi

    if gh auth status -h github.com >/dev/null 2>&1; then
      actual_login="$(gh api user --jq .login 2>/dev/null || true)"
      if [[ -n "$actual_login" ]]; then
        printf '%sSesion iniciada como:%s %s\n' "$DIM" "$RESET" "$actual_login" >/dev/tty
      fi
      if [[ -n "$expected_login" && -n "$actual_login" && "$expected_login" != "$actual_login" ]]; then
        warn "GitHub CLI autenticado como $actual_login y no como $expected_login."
      else
        ok "GitHub CLI autenticado."
      fi
      printf '\nPulsa Enter para continuar...' >/dev/tty
      IFS= read -r _confirm </dev/tty
    else
      fatal "GitHub CLI sigue sin autenticar tras el login por token."
    fi
  fi

  if gh auth setup-git -h github.com >/dev/null 2>&1; then
    ok "Git configurado para usar credenciales de gh."
  else
    warn "No se pudo ejecutar gh auth setup-git; git puede pedir credenciales al clonar."
  fi
}

configure_git_identity() {
  local default_name default_email name email
  default_name="$(git config --global user.name || true)"
  default_email="$(git config --global user.email || true)"
  name="$(ask_value "Nombre Git para commits" "$default_name")"
  email="$(ask_value "Email Git para commits" "$default_email")"

  if [[ -n "$name" ]]; then
    git config --global user.name "$name"
    ok "git user.name configurado."
  else
    pending "git user.name queda pendiente."
  fi

  if [[ -n "$email" ]]; then
    git config --global user.email "$email"
    ok "git user.email configurado."
  else
    pending "git user.email queda pendiente."
  fi
}

repo_dirty() {
  local path="$1"
  [[ -n "$(git -C "$path" status --porcelain)" ]]
}

remote_branch_exists() {
  local url="$1"
  local branch="$2"
  [[ -n "$branch" ]] && git ls-remote --exit-code --heads "$url" "$branch" >/dev/null 2>&1
}

sync_repo() {
  local label="$1"
  local url="$2"
  local path="$3"
  local branch="$4"
  local parent
  parent="$(dirname "$path")"
  mkdir -p "$parent"

  if [[ -d "$path/.git" ]]; then
    phase "Sincronizando $label"
    if repo_dirty "$path"; then
      pending "$label tiene cambios locales; no se sobrescribe."
      return 2
    fi

    git -C "$path" fetch --all --prune
    if remote_branch_exists "$url" "$branch"; then
      git -C "$path" checkout -B "$branch" "origin/$branch"
      git -C "$path" pull --ff-only origin "$branch"
    else
      warn "La rama $branch no existe en $label; se usa la rama remota por defecto."
      git -C "$path" pull --ff-only
    fi
    ok "$label sincronizado en $path."
    return 0
  fi

  phase "Clonando $label"
  if remote_branch_exists "$url" "$branch"; then
    git clone --branch "$branch" --single-branch "$url" "$path"
  else
    warn "La rama $branch no existe en $label; se clona la rama por defecto."
    git clone "$url" "$path"
  fi
  ok "$label clonado en $path."
}

resolve_common_repo() {
  if [[ -f "$TFG_PATH/scripts/bootstrap_native_tfg.sh" ]]; then
    printf '%s' "$TFG_PATH"
    return 0
  fi
  if [[ -f "$LOCALTFG_PATH/scripts/bootstrap_native_tfg.sh" ]]; then
    printf '%s' "$LOCALTFG_PATH"
    return 0
  fi
  return 1
}

run_private_bootstrap_if_present() {
  local private_bootstrap="$LOCALTFG_PATH/PRIVADO/scripts/bootstrap_privado.sh"
  if [[ -f "$private_bootstrap" ]]; then
    PRIVATE_BOOTSTRAP_RUN="true"
    bash "$private_bootstrap"
  else
    ok "No hay extension PRIVADO que ejecutar."
  fi
}

print_access_summary() {
  phase "Resumen de acceso"
  printf 'Usuario remoto: %s\n' "$(target_user)"
  printf 'Hostname: %s\n' "$(hostname)"
  printf 'IPv4 locales: %s\n' "$(hostname -I 2>/dev/null | xargs || echo 'desconocida')"
  if [[ -f /etc/ssh/ssh_host_ed25519_key.pub ]]; then
    printf 'Fingerprint SSH ED25519: %s\n' "$(run_root ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub | awk '{print $2}')"
  fi
}

main() {
  clear 2>/dev/null || true
  printf '%sTFG cold start v2 para Ubuntu 22.04 nativo%s\n' "$BOLD" "$RESET"
  printf '%sEjecutalo por SSH despues de tfg-cold-ssh.sh. No necesita repo clonado.%s\n' "$DIM" "$RESET"

  validate_host
  configure_sudo_keepalive

  local common_repo

  phase "Estado inicial"
  printf 'Usuario Ubuntu detectado: %s\n' "$(target_user)"
  if systemctl is-active ssh >/dev/null 2>&1; then
    ok "SSH activo. La capa SSH se gestiona con tfg-cold-ssh.sh."
  else
    warn "SSH no aparece activo. Ejecuta primero tfg-cold-ssh.sh desde la Ubuntu local."
  fi

  phase "Comprobaciones de red y disco"
  printf 'Espacio libre en HOME: %s GB\n' "$(( $(df -Pk "$HOME" | awk 'NR==2 {print $4}') / 1024 / 1024 ))"
  probe_url "https://github.com" "GitHub"
  probe_url "https://cli.github.com/packages" "Repositorio GitHub CLI"
  probe_url "https://download.docker.com/linux/ubuntu" "Repositorio Docker"

  run_step "Instalar base minima" install_base_packages
  run_step "Instalar GitHub CLI" install_github_cli_repo
  run_step "Instalar Docker Engine" install_docker_repo_and_engine
  run_interactive_step "Login GitHub" ensure_gh_login
  run_interactive_step "Configurar identidad Git" configure_git_identity
  run_step "Clonar o actualizar LOCALTFG" sync_repo "LOCALTFG" "$LOCALTFG_URL" "$LOCALTFG_PATH" "$LOCALTFG_BRANCH"
  run_step "Clonar o actualizar TFG" sync_repo "TFG" "$TFG_URL" "$TFG_PATH" "$TFG_BRANCH"

  common_repo="$(resolve_common_repo)" || fatal "No se ha encontrado bootstrap comun en LOCALTFG ni en TFG."
  COMMON_REPO_PATH="$common_repo"

  run_step "Bootstrap comun del host" bash "$COMMON_REPO_PATH/scripts/bootstrap_native_tfg.sh"
  run_step "Bootstrap privado opcional" run_private_bootstrap_if_present

  run_step "Doctor SSH" bash "$COMMON_REPO_PATH/scripts/doctor_ssh_access.sh"
  run_step "Doctor Ubuntu host" bash "$COMMON_REPO_PATH/scripts/doctor_ubuntu_host.sh"
  run_step "Doctor ROS graphics" bash "$COMMON_REPO_PATH/scripts/doctor_ros_graphics.sh"
  run_step "Bundle auditoria Ubuntu" bash "$COMMON_REPO_PATH/scripts/collect_ubuntu_audit_bundle.sh"
  print_access_summary
  write_summary

  cat <<EOF

Resultado:
  LOCALTFG: $LOCALTFG_PATH
  TFG:      $TFG_PATH
  Comun:    $COMMON_REPO_PATH
  Privado:  $(if [[ "$PRIVATE_BOOTSTRAP_RUN" == "true" ]]; then echo "ejecutado"; else echo "no detectado"; fi)

Logs:
  $CONSOLE_LOG
  $LATEST_DIR/tfg_cold_start_summary.txt
  $LATEST_DIR/tfg_cold_start_summary.json

Desde tu PC:
  ssh $(target_user)@<ip-impresa-arriba>

Si Windows avisa "REMOTE HOST IDENTIFICATION HAS CHANGED":
  ssh-keygen -R <ip-del-host>
  ssh $(target_user)@<ip-del-host>
EOF

  bootstrap_exit_code
}

main "$@"
