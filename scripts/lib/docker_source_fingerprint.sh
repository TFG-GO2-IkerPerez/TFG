#!/usr/bin/env bash

tfg_gateway_source_fingerprint() {
  local repo_root="${1:?Falta repo_root}"
  local helper_dir
  local -a source_paths=(
    ".dockerignore"
    "compose"
    "docker"
    "requirements-dev.txt"
    "requirements-asr-gpu.txt"
    "ros2_ws/src"
    "scripts/build_docker_stack.sh"
    "scripts/lib/docker_source_fingerprint.sh"
    "scripts/run_voice_nav2_demo.sh"
  )

  (
    cd "$repo_root"
    helper_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
    # shellcheck source=scripts/lib/git_worktree_env.sh
    source "$helper_dir/git_worktree_env.sh"
    tfg_normalize_git_worktree_env "$repo_root"
    {
      git rev-parse --verify HEAD 2>/dev/null || printf 'no-git-head\n'
      git status --porcelain --untracked-files=normal -- "${source_paths[@]}"
      git diff --binary -- "${source_paths[@]}"
      git diff --cached --binary -- "${source_paths[@]}"
    } | sha256sum | awk '{print $1}'
  )
}

tfg_gateway_dependency_fingerprint() {
  local repo_root="${1:?Falta repo_root}"
  local -a dependency_paths=(
    "docker/base/Dockerfile"
    "docker/unitree/Dockerfile"
    "docker/dev/Dockerfile"
    "requirements-dev.txt"
    "requirements-asr-gpu.txt"
  )

  (
    cd "$repo_root"
    sha256sum "${dependency_paths[@]}" | sha256sum | awk '{print $1}'
  )
}
