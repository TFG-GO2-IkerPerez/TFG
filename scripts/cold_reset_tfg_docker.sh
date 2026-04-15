#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
compose_project_name="${TFG_COMPOSE_PROJECT:-tfg-go2}"
source_repo_url="${SOURCE_REPO_URL:-https://github.com/TFG-GO2-IkerPerez/TFG}"
project_image_source_label="org.opencontainers.image.source=${source_repo_url}"
down_stack_script="${repo_root}/scripts/down_tfg_stack.sh"

volume_names=(
  "${compose_project_name}_ros2_build"
  "${compose_project_name}_ros2_install"
  "${compose_project_name}_ros2_log"
  "${compose_project_name}_pip_cache"
)

if ! docker info >/dev/null 2>&1; then
  echo "Docker no tiene daemon Linux disponible. Arranca Docker Desktop o Docker Engine antes de ejecutar el reset frio." >&2
  exit 1
fi

"${down_stack_script}"

if ! existing_volumes_output="$(docker volume ls --format "{{.Name}}")"; then
  echo "No se pudieron listar los volumenes de Docker. Abortando el reset frio para evitar un estado inconsistente." >&2
  exit 1
fi

if [[ -n "${existing_volumes_output}" ]]; then
  mapfile -t existing_volumes <<< "${existing_volumes_output}"
else
  existing_volumes=()
fi

for volume_name in "${volume_names[@]}"; do
  if printf '%s\n' "${existing_volumes[@]}" | grep -Fxq "${volume_name}"; then
    echo "Removing volume ${volume_name}"
    docker volume rm "${volume_name}"
  else
    echo "Volume not present: ${volume_name}"
  fi
done

docker image prune -f --filter "label=${project_image_source_label}"

echo "Cold reset TFG completado: stack bajado, volumenes del proyecto eliminados y residuos colgantes podados."
