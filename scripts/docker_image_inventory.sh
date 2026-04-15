#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source_repo_url="${SOURCE_REPO_URL:-https://github.com/TFG-GO2-IkerPerez/TFG}"
project_image_source_label="org.opencontainers.image.source=${source_repo_url}"
compose_project_name="${TFG_COMPOSE_PROJECT:-tfg-go2}"
volume_names=(
  "${compose_project_name}_ros2_build"
  "${compose_project_name}_ros2_install"
  "${compose_project_name}_ros2_log"
  "${compose_project_name}_pip_cache"
)

if ! docker info >/dev/null 2>&1; then
  echo "Docker no tiene daemon Linux disponible. Arranca Docker Desktop o Docker Engine antes de revisar imagenes." >&2
  exit 1
fi

echo "== Imagenes TFG etiquetadas =="
docker image ls --filter "reference=tfg/*" --format "table {{.Repository}}\t{{.Tag}}\t{{.ID}}\t{{.CreatedSince}}\t{{.Size}}" || exit 1
echo
echo "== Imagenes TFG colgantes =="
docker image ls --filter dangling=true --filter "label=${project_image_source_label}" --format "table {{.Repository}}\t{{.Tag}}\t{{.ID}}\t{{.CreatedSince}}\t{{.Size}}" || exit 1
echo
echo "== Contenedores TFG =="
{
  docker ps -a --filter "label=${project_image_source_label}" --format "{{.Names}}\t{{.Image}}\t{{.Status}}"
  docker ps -a --filter "label=com.docker.compose.project=${compose_project_name}" --format "{{.Names}}\t{{.Image}}\t{{.Status}}"
} | awk 'BEGIN { print "NAMES\tIMAGE\tSTATUS" } NF && !seen[$0]++'
echo
echo "== Volumenes TFG =="
docker volume ls --format "{{.Name}}\t{{.Driver}}" | awk -v list="$(IFS=,; echo "${volume_names[*]}")" '
BEGIN {
  split(list, entries, ",")
  for (i in entries) keep[entries[i]] = 1
  print "NAME\tDRIVER"
}
keep[$1] {
  print
  found = 1
}
END {
  if (!found) print "<vacio>"
}'
