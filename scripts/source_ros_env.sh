#!/usr/bin/env bash
set -euo pipefail

_tfg_repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

for ros_setup in /opt/ros/humble/setup.bash /opt/ros/jazzy/setup.bash; do
  if [[ -f "$ros_setup" ]]; then
    set +u
    # shellcheck disable=SC1090
    . "$ros_setup"
    set -u
    break
  fi
done

env_candidate=""
if [[ -f "$_tfg_repo_root/.env" ]]; then
  env_candidate="$_tfg_repo_root/.env"
elif [[ -f "$_tfg_repo_root/env/ubuntu.desktop.env.example" ]]; then
  env_candidate="$_tfg_repo_root/env/ubuntu.desktop.env.example"
elif [[ -f "$_tfg_repo_root/.env.example" ]]; then
  env_candidate="$_tfg_repo_root/.env.example"
fi

if [[ -n "$env_candidate" ]]; then
  set -a
  # shellcheck disable=SC1090
  . "$env_candidate"
  set +a
fi

export RMW_IMPLEMENTATION="${RMW_IMPLEMENTATION:-rmw_cyclonedds_cpp}"
