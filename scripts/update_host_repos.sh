#!/usr/bin/env bash
set -euo pipefail

main_repo="${TFG_PATH:-$HOME/TFG/TFG}"
local_repo="${LOCALTFG_PATH:-$HOME/TFG/LOCAL/LOCALTFG}"
main_branch="${TFG_BRANCH:-promote/dual-host-readiness}"
local_branch="${LOCALTFG_BRANCH:-cx/remote-dev-stack}"

phase() {
  printf '\n[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"
}

pass() {
  printf '[PASS] %s\n' "$*"
}

fail() {
  printf '[FAIL] %s\n' "$*" >&2
}

require_clean_repo() {
  local repo_path="$1"
  local label="$2"
  if [[ ! -d "$repo_path/.git" ]]; then
    fail "$label no existe o no es un repositorio Git: $repo_path"
    return 1
  fi

  if [[ -n "$(git -C "$repo_path" status --short)" ]]; then
    fail "$label tiene cambios locales; no se hace pull automatico."
    git -C "$repo_path" status --short
    return 1
  fi
}

update_repo() {
  local repo_path="$1"
  local expected_branch="$2"
  local label="$3"
  local current_branch

  require_clean_repo "$repo_path" "$label"

  current_branch="$(git -C "$repo_path" rev-parse --abbrev-ref HEAD)"
  if [[ "$current_branch" != "$expected_branch" ]]; then
    fail "$label esta en $current_branch y se esperaba $expected_branch."
    return 1
  fi

  phase "Actualizando $label"
  git -C "$repo_path" fetch --prune origin
  git -C "$repo_path" pull --ff-only origin "$expected_branch"
  pass "$label actualizado en $expected_branch"
}

update_repo "$main_repo" "$main_branch" "TFG"
update_repo "$local_repo" "$local_branch" "LOCALTFG"

phase "Resumen"
printf 'TFG:      %s (%s)\n' "$main_repo" "$main_branch"
printf 'LOCALTFG: %s (%s)\n' "$local_repo" "$local_branch"
