#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source_repo_url="${SOURCE_REPO_URL:-https://github.com/TFG-GO2-IkerPerez/TFG}"
project_image_source_label="org.opencontainers.image.source=${source_repo_url}"
compose_project_name="${TFG_COMPOSE_PROJECT:-tfg-go2}"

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
{
  docker volume inspect tfg-go2_ros2_build --format "{{.Name}}\t{{.Driver}}\t{{.Mountpoint}}\t{{.Scope}}\t{{.CreatedAt}}" 2>/dev/null || true
  docker volume inspect tfg-go2_ros2_install --format "{{.Name}}\t{{.Driver}}\t{{.Mountpoint}}\t{{.Scope}}\t{{.CreatedAt}}" 2>/dev/null || true
  docker volume inspect tfg-go2_ros2_log --format "{{.Name}}\t{{.Driver}}\t{{.Mountpoint}}\t{{.Scope}}\t{{.CreatedAt}}" 2>/dev/null || true
  docker volume inspect tfg-go2_pip_cache --format "{{.Name}}\t{{.Driver}}\t{{.Mountpoint}}\t{{.Scope}}\t{{.CreatedAt}}" 2>/dev/null || true
} | awk 'BEGIN { print "NAME\tDRIVER\tMOUNTPOINT\tSCOPE\tCREATED" } NF && !seen[$0]++'
