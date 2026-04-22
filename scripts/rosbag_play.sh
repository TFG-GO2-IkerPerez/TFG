#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

usage() {
  cat <<EOF
Uso:
  ./scripts/rosbag_play.sh <ruta-a-bag> [argumentos extra de ros2 bag play]
EOF
}

if [[ $# -lt 1 ]]; then
  usage >&2
  exit 1
fi

bag_path="$1"
shift

resolved_bag_path="$bag_path"
if [[ ! -d "$resolved_bag_path" && -d "$repo_root/$bag_path" ]]; then
  resolved_bag_path="$repo_root/$bag_path"
fi

if [[ ! -d "$resolved_bag_path" ]]; then
  echo "No existe la bag: $bag_path" >&2
  exit 1
fi

# shellcheck disable=SC1091
source "$repo_root/scripts/source_ros_env.sh"
exec ros2 bag play "$resolved_bag_path" "$@"
