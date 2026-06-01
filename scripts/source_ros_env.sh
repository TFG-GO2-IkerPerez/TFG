#!/usr/bin/env bash
set -euo pipefail

_tfg_repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

load_env_defaults() {
  local env_file="$1"
  local raw_line=""
  local key=""

  while IFS= read -r raw_line || [[ -n "$raw_line" ]]; do
    [[ "$raw_line" =~ ^[[:space:]]*# ]] && continue
    [[ -z "${raw_line//[[:space:]]/}" ]] && continue

    key="${raw_line%%=*}"
    key="${key//[[:space:]]/}"
    [[ -n "$key" ]] || continue

    # Mantiene overrides del usuario o del host ya exportados.
    if [[ -n "${!key+x}" ]]; then
      continue
    fi

    eval "export ${raw_line}"
  done < "$env_file"
}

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
  load_env_defaults "$env_candidate"
fi

export RMW_IMPLEMENTATION="${RMW_IMPLEMENTATION:-rmw_cyclonedds_cpp}"

workspace_setup="$_tfg_repo_root/ros2_ws/install/setup.bash"
if [[ "${TFG_SOURCE_WORKSPACE_OVERLAY:-1}" == "1" && -f "$workspace_setup" ]]; then
  set +u
  # shellcheck disable=SC1090
  . "$workspace_setup"
  set -u
fi
