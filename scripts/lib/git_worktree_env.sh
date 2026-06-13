#!/usr/bin/env bash

tfg_normalize_git_worktree_env() {
  local repo_root="${1:?Falta repo_root}"
  local gitdir

  if [[ ! -f "$repo_root/.git" ]]; then
    return 0
  fi

  gitdir="$(sed -n 's/^gitdir: //p' "$repo_root/.git" | head -n1)"
  if [[ -z "$gitdir" ]]; then
    return 0
  fi

  if [[ "$gitdir" =~ ^[A-Za-z]:[/\\] ]] && command -v wslpath >/dev/null 2>&1; then
    export GIT_DIR
    export GIT_WORK_TREE
    GIT_DIR="$(wslpath -u "$gitdir")"
    GIT_WORK_TREE="$repo_root"
  fi
}
