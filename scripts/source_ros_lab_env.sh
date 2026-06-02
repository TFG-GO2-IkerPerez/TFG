#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# shellcheck disable=SC1091
source "$repo_root/scripts/source_ros_env.sh"

lab_env="${TFG_ROS_LAB_ENV:-$HOME/.config/tfg/ros_lab.env}"
if [[ -f "$lab_env" ]]; then
  # shellcheck disable=SC1090
  source "$lab_env"
fi

unset ROS_LOCALHOST_ONLY
export RMW_IMPLEMENTATION="${RMW_IMPLEMENTATION:-rmw_cyclonedds_cpp}"
export ROS_DOMAIN_ID="${ROS_DOMAIN_ID:-0}"
