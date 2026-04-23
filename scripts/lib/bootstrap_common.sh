#!/usr/bin/env bash

if [[ -n "${TFG_BOOTSTRAP_COMMON_LOADED:-}" ]]; then
  return 0
fi
TFG_BOOTSTRAP_COMMON_LOADED=1

BOOTSTRAP_WARN_COUNT=0
BOOTSTRAP_FAIL_COUNT=0
BOOTSTRAP_WARNINGS=()
BOOTSTRAP_FAILURES=()
BOOTSTRAP_LOG_DIR="${BOOTSTRAP_LOG_DIR:-}"
BOOTSTRAP_VERBOSE="${BOOTSTRAP_VERBOSE:-0}"

if [[ -t 1 ]]; then
  BOOTSTRAP_BOLD="$(printf '\033[1m')"
  BOOTSTRAP_DIM="$(printf '\033[2m')"
  BOOTSTRAP_GREEN="$(printf '\033[32m')"
  BOOTSTRAP_YELLOW="$(printf '\033[33m')"
  BOOTSTRAP_RED="$(printf '\033[31m')"
  BOOTSTRAP_BLUE="$(printf '\033[34m')"
  BOOTSTRAP_RESET="$(printf '\033[0m')"
else
  BOOTSTRAP_BOLD=""
  BOOTSTRAP_DIM=""
  BOOTSTRAP_GREEN=""
  BOOTSTRAP_YELLOW=""
  BOOTSTRAP_RED=""
  BOOTSTRAP_BLUE=""
  BOOTSTRAP_RESET=""
fi

phase() {
  printf '\n%s[%s] %s%s\n' "$BOOTSTRAP_BLUE$BOOTSTRAP_BOLD" "$(date '+%Y-%m-%d %H:%M:%S')" "$*" "$BOOTSTRAP_RESET"
}

pass() {
  printf '%s[PASS]%s %s\n' "$BOOTSTRAP_GREEN" "$BOOTSTRAP_RESET" "$*"
}

warn() {
  printf '%s[WARN]%s %s\n' "$BOOTSTRAP_YELLOW" "$BOOTSTRAP_RESET" "$*"
  BOOTSTRAP_WARN_COUNT=$((BOOTSTRAP_WARN_COUNT + 1))
  BOOTSTRAP_WARNINGS+=("$*")
}

pending() {
  printf '%s[PENDING]%s %s\n' "$BOOTSTRAP_YELLOW" "$BOOTSTRAP_RESET" "$*"
  BOOTSTRAP_WARN_COUNT=$((BOOTSTRAP_WARN_COUNT + 1))
  BOOTSTRAP_WARNINGS+=("$*")
}

fail() {
  printf '%s[FAIL]%s %s\n' "$BOOTSTRAP_RED" "$BOOTSTRAP_RESET" "$*"
  BOOTSTRAP_FAIL_COUNT=$((BOOTSTRAP_FAIL_COUNT + 1))
  BOOTSTRAP_FAILURES+=("$*")
}

bootstrap_is_tty() {
  [[ -t 0 && -t 1 ]]
}

prepare_log_dir() {
  BOOTSTRAP_LOG_DIR="$1"
  mkdir -p "$BOOTSTRAP_LOG_DIR"
}

bootstrap_safe_name() {
  printf '%s' "$1" | tr '[:space:]/:' '___'
}

bootstrap_exit_code() {
  if (( BOOTSTRAP_FAIL_COUNT > 0 )); then
    return 1
  fi
  if (( BOOTSTRAP_WARN_COUNT > 0 )); then
    return 2
  fi
  return 0
}

bootstrap_overall_status() {
  if (( BOOTSTRAP_FAIL_COUNT > 0 )); then
    printf 'FAIL'
  elif (( BOOTSTRAP_WARN_COUNT > 0 )); then
    printf 'WARN'
  else
    printf 'PASS'
  fi
}

run_root() {
  if [[ "$(id -u)" -eq 0 ]]; then
    "$@"
  elif [[ -n "${TFG_SUDO_PASSWORD:-}" ]]; then
    printf '%s\n' "$TFG_SUDO_PASSWORD" | sudo -S -p "" -v
    sudo -n "$@"
  elif bootstrap_is_tty; then
    sudo "$@"
  else
    sudo -n "$@"
  fi
}

apt_root() {
  DEBIAN_FRONTEND=noninteractive run_root \
    apt-get \
    -o Dpkg::Use-Pty=0 \
    -o APT::Color=0 \
    "$@"
}

docker_cli_available() {
  command -v docker >/dev/null 2>&1
}

docker_ready_for_current_user() {
  docker_cli_available && docker info >/dev/null 2>&1
}

docker_ready_via_root() {
  docker_cli_available && run_root docker info >/dev/null 2>&1
}

git_worktree_dirty() {
  local repo_path="$1"
  if ! git -C "$repo_path" diff --quiet --ignore-submodules --; then
    return 0
  fi
  if ! git -C "$repo_path" diff --cached --quiet --ignore-submodules --; then
    return 0
  fi
  [[ -n "$(git -C "$repo_path" ls-files --others --exclude-standard)" ]]
}

resolve_remote_default_branch() {
  local target="$1"
  if [[ -d "$target/.git" ]]; then
    git -C "$target" symbolic-ref refs/remotes/origin/HEAD 2>/dev/null | sed 's@^refs/remotes/origin/@@'
    return 0
  fi
  git ls-remote --symref "$target" HEAD 2>/dev/null | awk '/^ref:/ {sub("refs/heads/", "", $2); print $2; exit}'
}

ensure_gh_auth() {
  if gh auth status >/dev/null 2>&1; then
    gh auth setup-git >/dev/null 2>&1 || true
    pass "GitHub CLI ya autenticado."
    return 0
  fi

  if ! bootstrap_is_tty; then
    fail "No hay TTY interactiva para autenticar GitHub CLI."
    return 1
  fi

  phase "GitHub CLI no autenticado. Abriendo login interactivo seguro"
  if gh auth login --hostname github.com --git-protocol https --web; then
    :
  elif gh auth login --hostname github.com --git-protocol https; then
    :
  else
    local token
    printf 'Token de GitHub (entrada oculta): ' >&2
    stty -echo
    IFS= read -r token
    stty echo
    printf '\n' >&2
    if [[ -z "$token" ]]; then
      fail "No se recibio token de GitHub."
      return 1
    fi
    printf '%s' "$token" | gh auth login --with-token
  fi

  printf '\nCuando el login de GitHub este terminado, pulsa Enter para continuar...' >&2
  IFS= read -r _confirm
  if ! gh auth status >/dev/null 2>&1; then
    fail "GitHub CLI sigue sin autenticar tras la confirmacion."
    return 1
  fi

  gh auth setup-git >/dev/null 2>&1 || true
  pass "GitHub CLI autenticado."
}

ghcr_login_with_gh() {
  if ! gh auth status >/dev/null 2>&1; then
    fail "gh no esta autenticado; no se puede iniciar sesion en GHCR."
    return 1
  fi

  if ! docker_cli_available; then
    warn "Docker CLI no esta disponible; se omite el login en GHCR."
    return 2
  fi

  if docker_ready_for_current_user; then
    :
  elif docker_ready_via_root; then
    warn "Docker esta instalado y el daemon responde, pero esta sesion aun no puede usar /var/run/docker.sock sin sudo."
    return 2
  else
    fail "Docker no esta listo; no se puede iniciar sesion en GHCR."
    return 1
  fi

  local gh_user
  gh_user="$(gh api user --jq .login)"
  gh auth token | docker login ghcr.io -u "$gh_user" --password-stdin
  pass "Sesion de GHCR lista para $gh_user."
}

run_step() {
  local name="$1"
  shift
  local safe_name
  safe_name="$(bootstrap_safe_name "$name")"
  local max_attempts="${BOOTSTRAP_MAX_ATTEMPTS:-2}"
  local attempt

  if [[ -z "$BOOTSTRAP_LOG_DIR" ]]; then
    fail "BOOTSTRAP_LOG_DIR no esta configurado antes de ejecutar $name."
    return 1
  fi

  for attempt in $(seq 1 "$max_attempts"); do
    local log_file="$BOOTSTRAP_LOG_DIR/${safe_name}.attempt${attempt}.log"
    local start_ts end_ts cmd_rc
    start_ts="$(date +%s)"
    phase "INICIO: $name (intento ${attempt}/${max_attempts})"
    printf '%sLog completo:%s %s\n' "$BOOTSTRAP_DIM" "$BOOTSTRAP_RESET" "$log_file"

    set +e
    if [[ "$BOOTSTRAP_VERBOSE" == "1" ]]; then
      "$@" 2>&1 | tee "$log_file"
      cmd_rc=${PIPESTATUS[0]}
    else
      "$@" >"$log_file" 2>&1
      cmd_rc=$?
    fi
    set -e

    end_ts="$(date +%s)"
    case "$cmd_rc" in
      0)
        pass "$name completado ($(("$end_ts" - "$start_ts"))s)."
        return 0
        ;;
      2)
        warn "$name finalizo con acciones pendientes."
        printf '%sUltimas lineas del log:%s\n' "$BOOTSTRAP_DIM" "$BOOTSTRAP_RESET"
        tail -n 20 "$log_file" || true
        return 0
        ;;
      *)
        if [[ "$attempt" -lt "$max_attempts" ]]; then
          warn "$name fallo tras $(("$end_ts" - "$start_ts"))s; reintentando."
          printf '%sUltimas lineas del log:%s\n' "$BOOTSTRAP_DIM" "$BOOTSTRAP_RESET"
          tail -n 30 "$log_file" || true
          sleep 3
        else
          fail "$name fallo tras $(("$end_ts" - "$start_ts"))s"
          printf '%sUltimas lineas del log:%s\n' "$BOOTSTRAP_DIM" "$BOOTSTRAP_RESET"
          tail -n 60 "$log_file" || true
          return "$cmd_rc"
        fi
        ;;
    esac
  done
}

run_inline_step() {
  local name="$1"
  shift
  local start_ts end_ts cmd_rc
  start_ts="$(date +%s)"
  phase "INICIO: $name"

  set +e
  "$@"
  cmd_rc=$?
  set -e

  end_ts="$(date +%s)"
  case "$cmd_rc" in
    0)
      phase "FIN: $name ($(("$end_ts" - "$start_ts"))s)"
      return 0
      ;;
    2)
      warn "$name finalizo con acciones pendientes."
      phase "FIN: $name ($(("$end_ts" - "$start_ts"))s)"
      return 0
      ;;
    *)
      fail "$name fallo tras $(("$end_ts" - "$start_ts"))s"
      return "$cmd_rc"
      ;;
  esac
}

write_summary_files() {
  local output_dir="$1"
  local stem="$2"
  mkdir -p "$output_dir"
  local overall
  overall="$(bootstrap_overall_status)"
  local txt_path="$output_dir/${stem}.txt"
  local json_path="$output_dir/${stem}.json"

  {
    printf 'overall_status=%s\n' "$overall"
    printf 'warnings=%s\n' "$BOOTSTRAP_WARN_COUNT"
    printf 'failures=%s\n' "$BOOTSTRAP_FAIL_COUNT"
    if (( ${#BOOTSTRAP_WARNINGS[@]} > 0 )); then
      printf '\n[WARNINGS]\n'
      printf '%s\n' "${BOOTSTRAP_WARNINGS[@]}"
    fi
    if (( ${#BOOTSTRAP_FAILURES[@]} > 0 )); then
      printf '\n[FAILURES]\n'
      printf '%s\n' "${BOOTSTRAP_FAILURES[@]}"
    fi
  } >"$txt_path"

  python3 - "$json_path" "$overall" "$BOOTSTRAP_WARN_COUNT" "$BOOTSTRAP_FAIL_COUNT" "${BOOTSTRAP_WARNINGS[@]}" -- "${BOOTSTRAP_FAILURES[@]}" <<'PY'
from __future__ import annotations

import json
import sys
from pathlib import Path


path = Path(sys.argv[1])
overall = sys.argv[2]
warn_count = int(sys.argv[3])
fail_count = int(sys.argv[4])
rest = sys.argv[5:]
separator = rest.index("--") if "--" in rest else len(rest)
warnings = rest[:separator]
failures = rest[separator + 1 :] if separator < len(rest) else []

payload = {
    "overall_status": overall,
    "warning_count": warn_count,
    "failure_count": fail_count,
    "warnings": warnings,
    "failures": failures,
}
path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
PY
}
