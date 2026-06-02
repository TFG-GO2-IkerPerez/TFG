#!/usr/bin/env bash
# Source helper for real Go2 Ethernet sessions.
#
# Usage:
#   source ./scripts/source_unitree_go2_env.sh
#
# It loads the generic lab DDS environment and, when available, the Unitree
# ROS2 message workspace built under .deps/unitree/unitree_ros2/cyclonedds_ws.

_tfg_unitree_repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# shellcheck disable=SC1091
source "$_tfg_unitree_repo_root/scripts/source_ros_lab_env.sh"

_tfg_unitree_setup="${TFG_UNITREE_ROS2_SETUP:-$_tfg_unitree_repo_root/.deps/unitree/unitree_ros2/cyclonedds_ws/install/setup.bash}"

unset TFG_UNITREE_ROS2_SETUP_LOADED
unset TFG_UNITREE_ROS2_SETUP_MISSING

if [[ -f "$_tfg_unitree_setup" ]]; then
  _tfg_unitree_restore_nounset="false"
  case "$-" in
    *u*) _tfg_unitree_restore_nounset="true"; set +u ;;
  esac

  # shellcheck disable=SC1090
  source "$_tfg_unitree_setup"

  if [[ "$_tfg_unitree_restore_nounset" == "true" ]]; then
    set -u
  fi

  export TFG_UNITREE_ROS2_SETUP_LOADED="$_tfg_unitree_setup"
else
  export TFG_UNITREE_ROS2_SETUP_MISSING="$_tfg_unitree_setup"
fi

unset ROS_LOCALHOST_ONLY
export RMW_IMPLEMENTATION="${RMW_IMPLEMENTATION:-rmw_cyclonedds_cpp}"
export ROS_DOMAIN_ID="${ROS_DOMAIN_ID:-0}"
