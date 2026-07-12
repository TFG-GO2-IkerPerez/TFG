#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
compose_file="${repo_root}/compose/compose.yaml"
source_repo_url="${SOURCE_REPO_URL:-https://github.com/TFG-GO2-IkerPerez/TFG}"
project_image_source_label="org.opencontainers.image.source=${source_repo_url}"
compose_project_name="${TFG_COMPOSE_PROJECT:-tfg-go2}"
stop_compose_project=0
compose_profiles=(dev voice sim hw asr-whisper asr-vosk asr-openai)

case "${1:-}" in
  "") ;;
  --stop-compose-project)
    stop_compose_project=1
    ;;
  -h|--help)
    cat <<'EOF'
Uso: ./scripts/prune_tfg_docker_artifacts.sh [--stop-compose-project]

Elimina solo imagenes Docker colgantes con la etiqueta del repositorio TFG.
Con --stop-compose-project cierra antes los servicios del proyecto y sus
orphan containers. No ejecuta docker system prune ni borra volumenes/modelos.
EOF
    exit 0
    ;;
  *)
    printf 'Argumento no reconocido: %s\n' "$1" >&2
    exit 2
    ;;
esac

if ! docker info >/dev/null 2>&1; then
  echo "Docker no tiene daemon Linux disponible. Arranca Docker Desktop o Docker Engine antes de limpiar artefactos." >&2
  exit 1
fi

if (( stop_compose_project == 1 )); then
  docker compose -f "$compose_file" \
    --profile "${compose_profiles[0]}" \
    --profile "${compose_profiles[1]}" \
    --profile "${compose_profiles[2]}" \
    --profile "${compose_profiles[3]}" \
    --profile "${compose_profiles[4]}" \
    --profile "${compose_profiles[5]}" \
    --profile "${compose_profiles[6]}" \
    down --remove-orphans
fi

mapfile -t tfg_containers < <(
  {
    docker ps -a --filter "label=${project_image_source_label}" --format "{{.Names}}"
    docker ps -a --filter "label=com.docker.compose.project=${compose_project_name}" --format "{{.Names}}"
  } | awk 'NF && !seen[$0]++'
)
if (( ${#tfg_containers[@]} > 0 )); then
  printf 'Siguen existiendo contenedores TFG (%s). La poda eliminara solo imagenes colgantes no usadas.\n' "$(IFS=', '; echo "${tfg_containers[*]}")" >&2
fi

docker image prune -f --filter "label=${project_image_source_label}"
