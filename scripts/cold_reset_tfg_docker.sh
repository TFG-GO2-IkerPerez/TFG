#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
compose_project_name="${TFG_COMPOSE_PROJECT:-tfg-go2}"
source_repo_url="${SOURCE_REPO_URL:-https://github.com/TFG-GO2-IkerPerez/TFG}"
project_image_source_label="org.opencontainers.image.source=${source_repo_url}"
project_volumes=(
  "${compose_project_name}_ros2_build"
  "${compose_project_name}_ros2_install"
  "${compose_project_name}_ros2_log"
  "${compose_project_name}_pip_cache"
)

"${repo_root}/scripts/down_tfg_stack.sh"

for volume in "${project_volumes[@]}"; do
  if docker volume inspect "${volume}" >/dev/null 2>&1; then
    echo "Removing volume ${volume}"
    docker volume rm "${volume}"
  fi
done

if docker image ls --filter dangling=true --filter "label=${project_image_source_label}" -q | grep -q .; then
  echo "Pruning dangling TFG images"
  docker image prune -f --filter "label=${project_image_source_label}"
fi

echo "Cold reset TFG completed"
