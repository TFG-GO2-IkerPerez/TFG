#!/usr/bin/env bash

tfg_gateway_source_fingerprint() {
  local repo_root="${1:?Falta repo_root}"
  local -a source_paths=(
    ".dockerignore"
    "compose"
    "docker"
    "requirements-dev.txt"
    "ros2_ws/src"
    "scripts/build_docker_stack.sh"
    "scripts/lib/docker_source_fingerprint.sh"
    "scripts/run_voice_nav2_demo.sh"
  )

  (
    cd "$repo_root"
    {
      git rev-parse --verify HEAD 2>/dev/null || printf 'no-git-head\n'
      git status --porcelain --untracked-files=normal -- "${source_paths[@]}"
      git diff --binary -- "${source_paths[@]}"
      git diff --cached --binary -- "${source_paths[@]}"
    } | sha256sum | awk '{print $1}'
  )
}
