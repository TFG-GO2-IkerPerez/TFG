#!/usr/bin/env bash
set -euo pipefail

state_dir="${TFG_COLD_STACK_STATE:-$HOME/.local/state/tfg-cold-stack}"
log_dir="$state_dir/logs"
latest_dir="$state_dir/latest"
mkdir -p "$log_dir" "$latest_dir"
log_file="$log_dir/$(date '+%Y%m%d-%H%M%S')-01-instalar-stack-tfg.log"
exec > >(tee -a "$log_file") 2>&1

tfg_root="${TFG_ROOT:-$HOME/TFG}"
tfg_repo="${TFG_PATH:-$tfg_root/TFG}"
local_repo="${LOCALTFG_PATH:-$tfg_root/LOCAL/LOCALTFG}"
tfg_url="${TFG_URL:-https://github.com/TFG-GO2-IkerPerez/TFG.git}"
local_url="${LOCALTFG_URL:-https://github.com/ikerperez12/LOCALTFG.git}"
tfg_branch="${TFG_BRANCH:-promote/dual-host-readiness}"
local_branch="${LOCALTFG_BRANCH:-cx/remote-dev-stack}"

phase() { printf '\n[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"; }
pass() { printf '[PASS] %s\n' "$*"; }
warn() { printf '[WARN] %s\n' "$*"; }
fail() { printf '[FAIL] %s\n' "$*" >&2; }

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
  DEBIAN_FRONTEND=noninteractive run_root apt-get -o Dpkg::Use-Pty=0 -o APT::Color=0 "$@"
}

require_clean_repo() {
  local repo_path="$1"
  local label="$2"
  if [[ -d "$repo_path/.git" && -n "$(git -C "$repo_path" status --short)" ]]; then
    fail "$label tiene cambios locales. No se hace pull automatico."
    git -C "$repo_path" status --short
    return 1
  fi
}

clone_or_update() {
  local url="$1"
  local branch="$2"
  local path="$3"
  local label="$4"

  if [[ -d "$path/.git" ]]; then
    require_clean_repo "$path" "$label"
    git -C "$path" fetch --prune origin
    git -C "$path" checkout "$branch"
    git -C "$path" pull --ff-only origin "$branch"
    pass "$label actualizado en $branch"
  else
    mkdir -p "$(dirname "$path")"
    git clone --branch "$branch" "$url" "$path"
    pass "$label clonado en $path"
  fi
}

install_github_cli() {
  if command -v gh >/dev/null 2>&1; then
    pass "GitHub CLI ya instalado."
    return 0
  fi
  run_root install -d -m 0755 /etc/apt/keyrings
  curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg | \
    run_root tee /etc/apt/keyrings/githubcli-archive-keyring.gpg >/dev/null
  run_root chmod go+r /etc/apt/keyrings/githubcli-archive-keyring.gpg
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" | \
    run_root tee /etc/apt/sources.list.d/github-cli.list >/dev/null
  apt_root update
  apt_root install -y gh
}

install_docker() {
  if command -v docker >/dev/null 2>&1; then
    pass "Docker CLI ya instalado."
    return 0
  fi
  run_root install -d -m 0755 /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg | \
    run_root gpg --dearmor -o /etc/apt/keyrings/docker.gpg
  run_root chmod a+r /etc/apt/keyrings/docker.gpg
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" | \
    run_root tee /etc/apt/sources.list.d/docker.list >/dev/null
  apt_root update
  apt_root install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
  run_root usermod -aG docker "$USER" || true
  run_root systemctl enable --now docker
}

ensure_gh_auth() {
  if gh auth status >/dev/null 2>&1; then
    gh auth setup-git >/dev/null 2>&1 || true
    pass "GitHub CLI autenticado."
    return 0
  fi
  if [[ ! -t 0 ]]; then
    warn "gh no esta autenticado y no hay TTY. LOCALTFG privado puede fallar."
    return 0
  fi
  phase "Login GitHub CLI"
  gh auth login --hostname github.com --git-protocol https --web || gh auth login --hostname github.com --git-protocol https
  gh auth setup-git >/dev/null 2>&1 || true
}

phase "Base fria 01: instalar stack TFG"
if [[ ! -f /etc/os-release ]]; then
  fail "No existe /etc/os-release."
  exit 1
fi

# shellcheck disable=SC1091
. /etc/os-release
if [[ "${ID:-}" != "ubuntu" || "${VERSION_ID:-}" != "22.04" ]]; then
  fail "Este script exige Ubuntu 22.04. Detectado: ${PRETTY_NAME:-desconocido}."
  exit 1
fi

phase "Base APT"
apt_root update
apt_root install -y git curl ca-certificates gnupg lsb-release software-properties-common build-essential python3 python3-venv python3-pip
install_github_cli
install_docker
ensure_gh_auth

phase "Repositorios"
clone_or_update "$local_url" "$local_branch" "$local_repo" "LOCALTFG"
clone_or_update "$tfg_url" "$tfg_branch" "$tfg_repo" "TFG"

phase "Exportando base fria del repo"
"$tfg_repo/scripts/export_base_fria.sh" || warn "No se pudo exportar ~/TFG/base fria."

phase "Orquestador caliente"
cd "$tfg_repo"
"$tfg_repo/scripts/tfg_ubuntu_workstation.sh" all --headless

{
  printf 'status=%s\n' "PASS"
  printf 'log=%s\n' "$log_file"
  printf 'tfg=%s\n' "$tfg_repo"
  printf 'localtfg=%s\n' "$local_repo"
} >"$latest_dir/tfg_cold_stack_summary.txt"

cat <<EOF

[PASS] Base fria 01 completada
Log:     $log_file
Resumen: $latest_dir/tfg_cold_stack_summary.txt

Uso diario:
  cd ~/TFG/TFG
  ./scripts/tfg_ubuntu_workstation.sh validate
  ./scripts/tfg_ubuntu_workstation.sh smoke --headless
EOF
